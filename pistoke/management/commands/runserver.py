# -*- coding: utf-8 -*-

# pylint: disable=invalid-name
# pylint: disable=ungrouped-imports

import os
from pathlib import Path
import re
from typing import Optional
from urllib.parse import urlparse

from django.conf import settings
from django.core.asgi import get_asgi_application
from django.core.handlers.asgi import ASGIHandler
from django.core.management import CommandError

try:
  import uvicorn
except ImportError:
  uvicorn = None

from pistoke.kasittelija import WebsocketKasittelija


if 'django.contrib.staticfiles' in settings.INSTALLED_APPS:
  # Mikäli `staticfiles` on käytössä,
  # (1) periytetään `runserver`-komento
  #     kyseisessä sovelluksessa periytetystä `runserver`-komennosta ja
  # (2) käytetään erillistä ASGI-käsittelijää
  #     staattisten tiedostojen tarjoilemiseen.
  from django.contrib.staticfiles.management.commands.runserver import (
    Command as _Command
  )
  from django.contrib.staticfiles.handlers import StaticFilesHandlerMixin
  from django.utils.cache import add_never_cache_headers
  class static_handler(StaticFilesHandlerMixin, ASGIHandler):
    ''' Vrt. staticfiles.handlers.ASGIStaticFilesHandler '''
    def __init__(self):
      # pylint: disable=super-init-not-called
      # Ei kutsuta `ASGIHandler.__init__`-metodia,
      # joka lataa välikkeet (middleware); niitä ei tarvita.
      self.base_url = urlparse(self.get_base_url())
      # def __init__
    def serve(self, request):
      # Kielletään staattisten tiedostojen paikallinen välimuisti.
      tulos = super().serve(request)
      add_never_cache_headers(tulos)
      return tulos
      # def serve
    # class static_handler
  # if 'django.contrib.staticfiles' in settings.INSTALLED_APPS

else:
  # Muuten periytetään suoraan django.core-versiosta.
  from django.core.management.commands.runserver import (
    Command as _Command
  )
  static_handler = None
  # else


class Kasittelija:
  ''' Käsittele tulevat ASGI-pyynnöt oikean käsittelijän läpi. '''

  def __init__(self, django, websocket, static=False):
    ''' Alusta tyyppikohtaiset käsittelijät. '''
    self.django = django
    self.websocket = websocket
    self.static = static_handler() if static_handler and static else None
    # def __init__

  async def __call__(self, scope, receive, send):
    ''' Välitä pyyntö oikealle käsittelijälle otsaketietojen mukaan. '''
    # pylint: disable=not-callable, protected-access
    if scope['type'] == 'http':
      if self.static and self.static._should_handle(scope['path']):
        return await self.static(scope, receive, send)
      else:
        return await self.django(scope, receive, send)
    elif scope['type'] == 'websocket':
      return await self.websocket(scope, receive, send)
    else:
      raise ValueError(f'tuntematon pyyntö: {scope["type"]}')
    # async def __call__

  # class Kasittelija


# Luodaan kaksi erillistä ASGI-käsittelyfunktiota:
# staticfilesillä ja ilman sitä.
uvicorn_application = Kasittelija(
  django=get_asgi_application(),
  websocket=WebsocketKasittelija(),
)
uvicorn_application_static = Kasittelija(
  django=get_asgi_application(),
  websocket=WebsocketKasittelija(),
  static=True,
)


class Command(_Command):

  def add_arguments(self, parser):
    # pylint: disable=protected-access
    super().add_arguments(parser)
    # Mikäli uvicorn on asennettu, käytetään oletuksena
    # ASGI-palvelinta ja lisätään vipu WSGI:n käyttöön.
    # Lisätään myös uvicorn-lokitustasot mahdollisina
    # komentoriviparametreinä '-v'-vivulle.
    for a in parser._actions:
      if a.dest == 'verbosity':
        a.type = lambda s: int(s) if s in ['0', '1', '2', '3'] else s
        a.choices += [
          'critical', 'error', 'warning', 'info', 'debug', 'trace'
        ]
        break
    # Lisätään parametrit `--wsgi` ja `--asgi` palvelimen tyypin
    # valitsemiseksi.
    oletus_asgi = bool(uvicorn is not None)
    parser.add_argument(
      '--asgi',
      action='store_true',
      dest='asgi',
      default=oletus_asgi,
      help=f'Käynnistä ASGI-palvelin (oletus{"" if oletus_asgi else " WSGI"}).'
    )
    parser.add_argument(
      '--wsgi',
      action='store_false',
      dest='asgi',
      default=oletus_asgi,
      help=f'Käynnistä WSGI-palvelin (oletus{" ASGI" if oletus_asgi else ""}).'
    )
    parser.add_argument(
      '--ssl-keyfile',
      default=getattr(self, 'oletus_ssl_keyfile', None),
      help='SSL-avaintiedosto (HTTPS)',
    )
    parser.add_argument(
      '--ssl-certfile',
      default=getattr(self, 'oletus_ssl_certfile', None),
      help='SSL-varmennetiedosto (HTTPS)',
    )
    parser.add_argument(
      '--workers',
      type=int,
      default=1,
      help=(
        'Uvicorn-työsäikeiden määrä. Arvo >1 vaatii valitsimen --noreload.'
      ),
    )
    # def add_arguments

  def reload_excludes(self, juuri: Optional[str | Path] = None) -> set[str]:
    '''
    Ohitettavat tiedostot watchfiles-uudelleenlatauksen kannalta: mm.
    työhakemiston ja sen alipakettien `.gitignore`-tiedostojen ohitukset.
    '''
    # Oletuksena ohitettavat tiedostot.
    ohitukset: set[str] = {
      '.*', '.py[cod]*', '.sw.*', '~*', '*/__pycache__/*',
    }

    # Hakemistonimet, joihin os.walk ei laskeudu.
    karsittavat: set[str] = {
      '__pycache__', 'node_modules', 'venv', 'build', 'dist', 'htmlcov',
    }

    # Seurataan läpikäytyjä hakemistoja (laite, inode) -parina.
    nahdyt: set[tuple[int, int]] = set()
    juuripolku: Path = Path.cwd() if juuri is None else Path(juuri)

    # Käydään läpi joko työhakemisto tai annettu polku.
    for polku_str, hakemistot, tiedostot in os.walk(
      juuripolku,
      followlinks=True
    ):
      try:
        st: os.stat_result = os.stat(polku_str)
      except OSError:
        # Kielletään os.walkia laskeutumasta tähän hakemistoon.
        hakemistot[:] = []
        continue
      avain: tuple[int, int] = (st.st_dev, st.st_ino)
      if avain in nahdyt:
        hakemistot[:] = []
        continue
      nahdyt.add(avain)

      hakemisto: Path = Path(polku_str)
      ohitetut_alihakemistot: set[str] = set()

      # Ohitetaan `.git`-hakemistot suoraan polun perusteella.
      if '.git' in hakemistot:
        ohitukset.add(str((hakemisto / '.git').resolve()))

      if '.gitignore' in tiedostot:
        try:
          rivit: list[str] = (hakemisto / '.gitignore').read_text(
            encoding='utf-8', errors='ignore'
          ).splitlines()
        except OSError:
          rivit = []

        for rivi in rivit:
          # Käy läpi kukin epätyhjä .gitignore-rivi.
          rivi = rivi.strip()
          if not rivi or rivi.startswith('#') or rivi.startswith('!'):
            continue
          kuvio: str = re.sub(r'\\(.)', r'\1', rivi)
          vain_hakemisto: bool = kuvio.endswith('/')
          kuvio = kuvio.strip('/')
          # Poistetaan alun `**/`-etuliitteet: `Path.match()` täsmää jo
          # kaikilla syvyyksillä ilman niitä, ja `**`-kuviot saisivat
          # Uvicornin `resolve_reload_patterns`-funktion käymään koko
          # työhakemiston rekursiivisesti läpi jokaiselle kuviolle.
          while kuvio.startswith('**/'):
            kuvio = kuvio[3:]
          if not kuvio or '**' in kuvio:
            continue

          # Alihakemiston `.gitignore`-rivi `*` (esim. välimuistihakemisto)
          # tarkoittaa kyseisen hakemiston ohittamista, ei kaikkien
          # tiedostojen ohittamista koko projektissa.
          if kuvio == '*':
            if hakemisto != juuripolku:
              ohitukset.add(str(hakemisto.resolve()))
              hakemistot[:] = []
            continue

          # Olemassa olevat ohitetut hakemistot lisätään resolvoituina
          # absoluuttisina polkuina (Uvicorn resolvoi myös `reload_dirs`-
          # hakemistot), jotta `FileFilter` siirtää ne `exclude_dirs`-
          # listaan ja ohittaa ne kaikilla syvyyksillä ilman hidasta
          # `*/hakemisto/*`-globbausta.
          loytyi_hakemisto: bool = False
          if any(merkki in kuvio for merkki in '*?['):
            try:
              osumat: list[Path] = list(hakemisto.glob(kuvio))
            except OSError:
              osumat = []
            for osuma in osumat:
              try:
                if osuma.is_dir():
                  loytyi_hakemisto = True
                  ohitukset.add(str(osuma.resolve()))
                  if osuma.parent == hakemisto:
                    ohitetut_alihakemistot.add(osuma.name)
              except OSError:
                pass
          else:
            try:
              if (ehdokas := hakemisto / kuvio).is_dir():
                loytyi_hakemisto = True
                ohitukset.add(str(ehdokas.resolve()))
                if '/' not in kuvio:
                  ohitetut_alihakemistot.add(kuvio)
            except OSError:
              pass

          if not vain_hakemisto and not loytyi_hakemisto:
            ohitukset.add(kuvio)
          # for rivi in rivit
        # if '.gitignore' in tiedostot

      # Kielletään os.walkia laskeutumasta piilotettuihin (esim. `.git`,
      # `.tox`, `.pytest_cache`), karsittuihin tai ohitettuihin hakemistoihin.
      hakemistot[:] = [
        h for h in hakemistot
        if not h.startswith('.')
        and h not in karsittavat
        and h not in ohitetut_alihakemistot
        and not h.endswith('.egg-info')
      ]
      # for polku_str, hakemistot, tiedostot in os.walk

    return ohitukset
    # def reload_excludes

  def asgi_run(self, addr, port, asgi_handler, **options):
    if uvicorn is None:
      raise CommandError(
        'ASGI-palvelimen ajaminen edellyttää `uvicorn`-paketin käyttöä.'
        ' Asenna se komennolla `pip install uvicorn`.'
      )
    args = (asgi_handler, )
    kwargs = dict(
      host=addr,
      port=port,
      log_level={
        0: 'critical',
        #: 'error',
        #: 'warning',
        1: 'info',
        2: 'debug',
        3: 'trace',
      }.get(options['verbosity'], options['verbosity'] or 'info'),
      reload=options['use_reloader'],
      reload_includes=['*'],
      reload_excludes=(
        list(self.reload_excludes()) if options['use_reloader'] else []
      ),
      **(
        {'use_colors': True} if options['force_color']
        else {'use_colors': False} if options['no_color']
        else {}
      ),
      **({
        'ssl_keyfile': options['ssl_keyfile'],
        'ssl_certfile': options['ssl_certfile'],
      } if options['ssl_keyfile'] and options['ssl_certfile'] else {}),
      workers=options['workers'],
    )

    try:
      if options['verbosity'] == 'trace' or options['verbosity'] >= 3:
        self.stderr.write('\n'.join((
          '',
          'uvicorn.run(',
          '\n'.join(f'  {arvo!r},' for arvo in args),
          '\n'.join(f'  {avain}={arvo!r},' for avain, arvo in kwargs.items()),
          ')',
        )), self.style.SUCCESS)
    except TypeError:
      pass

    uvicorn.run(*args, **kwargs)
    # def asgi_run

  def run(self, **options):
    if options.get('asgi', False) and options['use_reloader']:
      # Ohita mahdollinen automaattinen uudelleenlataus tässä.
      # Käytetään `uvicorn --reload`-parametriä.
      self.inner_run(None, **options)
    else:
      super().run(**options)
    # def run

  class ASGIPalvelin(Exception):
    ''' Poikkeusluokka ASGI-käsittelyn ilmaisemiseksi. '''

  def inner_run(self, *args, **options):
    '''
    Mikäli super() nostaa em. poikkeuksen,
    suoritetaan ASGI-käsittelijä (Uvicorn).
    '''
    try:
      super().inner_run(*args, **options)
    except self.ASGIPalvelin:
      # Poimitaan haluttu sovellus käsillä olevasta moduulista.
      handler = __name__ + (
        ':uvicorn_application_static'
        if options.get('use_static_handler', False) and (
          settings.DEBUG or options['insecure_serving']
        )
        else ':uvicorn_application'
      )
      self.asgi_run(self.addr, int(self.port), handler, **options)
    # def inner_run

  def get_handler(self, *args, **options):
    if options.get('asgi', False):
      # Katkaistaan `super().inner_run`-metodin suoritus ennen
      # WSGI-palvelimen käynnistystä.
      raise self.ASGIPalvelin
    return super().get_handler(*args, **options)
    # def get_handler

  # class Command
