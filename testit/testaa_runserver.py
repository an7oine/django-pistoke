# -*- coding: utf-8 -*-

from pathlib import Path
import sys
import tempfile

from unittest.mock import MagicMock, patch

from django.core.management.base import CommandError
from django.core.management import call_command
from django.test import SimpleTestCase


class Runserver(SimpleTestCase):

  @patch('django.core.management.commands.runserver.Command.execute')
  @patch('pistoke.management.commands.runserver.Command.execute')
  def testaa_runserver_toteutus(self, mock1, mock2):
    ''' Suorittaako `python manage.py runserver` oikean toteutuksen? '''
    call_command('runserver')
    mock1.assert_called_once()
    mock2.assert_not_called()
    # def testaa_runserver_toteutus

  @patch('django.core.management.commands.runserver.Command.check_migrations', lambda self: None)
  def testaa_runserver_asgi_ei_uvicornia(self):
    ''' Nostaako `runserver --asgi` poikkeuksen ilman Uvicorn-asennusta? '''
    sys.modules['uvicorn'] = None
    with self.assertRaises(
      CommandError,
      msg='komento `manage.py runserver --asgi` ei nosta poikkeusta'
    ) as konteksti:
      call_command('runserver', '--asgi')
    sys.modules.pop('uvicorn')
    self.assertIn(
      'pip install uvicorn',
      str(konteksti.exception),
      msg='poikkeustekstissä ei mainita `pip install uvicorn`-komentoa'
    )
    # def testaa_runserver_asgi_ei_uvicornia

  @patch('django.core.management.commands.runserver.Command.check_migrations', lambda self: None)
  @patch('pistoke.management.commands.runserver.uvicorn')
  def testaa_runserver_asgi_uvicorn(self, mock):
    ''' Käynnistääkö `runserver --asgi` uvicorn-palvelimen? '''
    mock.run = MagicMock()
    call_command('runserver', '--asgi')
    mock.run.assert_called_once()
    # def testaa_runserver_asgi_uvicorn

  @patch('django.core.management.commands.runserver.Command.check_migrations', lambda self: None)
  @patch('django.core.management.commands.runserver.run')
  def testaa_runserver_wsgi(self, mock):
    ''' Käynnistääkö `runserver --wsgi` tavanomaisen Django-palvelimen? '''
    call_command('runserver', '--wsgi', '--noreload')
    mock.assert_called_once()
    # def testaa_runserver_wsgi

  def testaa_runserver_reload_excludes_gitignore(self):
    ''' Lukee juuren, alipakettien ja symlinkkien `.gitignore`-ohitukset. '''
    from pistoke.management.commands.runserver import Command as RunserverCommand
    with tempfile.TemporaryDirectory() as tmp:
      juuri = Path(tmp) / 'tyotila'
      ulkoinen = Path(tmp) / 'ulkoinen-paketti'
      juuri.mkdir()
      ulkoinen.mkdir()

      (juuri / '.gitignore').write_text(
        '# kommentti\n\n*.sqlite3\n*.dia\\~\n!tarkea.sqlite3\n**/settings/local.py\n',
        encoding='utf-8',
      )

      paketti = juuri / 'paketti'
      (paketti / '.tox' / 'py314' / 'lib').mkdir(parents=True)
      (paketti / 'oma.egg-info').mkdir(parents=True)
      (paketti / '.pytest_cache').mkdir(parents=True)
      (paketti / '.pytest_cache' / '.gitignore').write_text('*\n', encoding='utf-8')
      (paketti / 'valimuisti').mkdir(parents=True)
      (paketti / 'valimuisti' / '.gitignore').write_text('*\n', encoding='utf-8')
      (paketti / '.gitignore').write_text(
        '.tox\n*.egg-info/\nbuild/\n',
        encoding='utf-8',
      )

      (ulkoinen / '.tox').mkdir()
      (ulkoinen / '.gitignore').write_text('.tox\n*.log\n', encoding='utf-8')
      (juuri / 'linkki').symlink_to(ulkoinen)
      (ulkoinen / 'silmukka').symlink_to(juuri)

      ohitukset = RunserverCommand().reload_excludes(juuri)

      self.assertIn('*.sqlite3', ohitukset)
      self.assertIn('*.dia~', ohitukset)
      self.assertIn('settings/local.py', ohitukset)
      self.assertNotIn('*', ohitukset)
      self.assertNotIn('**/settings/local.py', ohitukset)
      self.assertNotIn('!tarkea.sqlite3', ohitukset)
      self.assertNotIn('# kommentti', ohitukset)
      self.assertIn(str((paketti / '.tox').resolve()), ohitukset)
      self.assertIn(str((paketti / 'oma.egg-info').resolve()), ohitukset)
      self.assertIn(str((paketti / 'valimuisti').resolve()), ohitukset)
      self.assertIn(str((ulkoinen / '.tox').resolve()), ohitukset)
      self.assertIn('*.log', ohitukset)

      try:
        from uvicorn.config import Config
        from uvicorn.supervisors.watchfilesreload import FileFilter
      except ImportError:
        pass
      else:
        suodatin = FileFilter(Config(
          'pistoke.management.commands.runserver:uvicorn_application',
          reload=True,
          reload_includes=['*'],
          reload_excludes=list(ohitukset),
        ))
        self.assertFalse(suodatin((paketti / '.tox' / 'py314' / 'lib' / 'a.py').resolve()))
        self.assertFalse(suodatin((paketti / 'valimuisti' / 'a.py').resolve()))
        self.assertFalse(suodatin((paketti / 'app' / 'settings' / 'local.py').resolve()))
        self.assertFalse(suodatin((paketti / 'data.sqlite3').resolve()))
        self.assertTrue(suodatin((paketti / 'moduuli.py').resolve()))
    # def testaa_runserver_reload_excludes_gitignore

  @patch('django.core.management.commands.runserver.Command.check_migrations', lambda self: None)
  @patch('pistoke.management.commands.runserver.uvicorn')
  def testaa_runserver_asgi_noreload_ei_skannaa_gitignorea(self, mock):
    ''' Ohittaako `--noreload` `.gitignore`-skannauksen? '''
    from pistoke.management.commands.runserver import Command as RunserverCommand
    mock.run = MagicMock()
    with patch.object(RunserverCommand, 'reload_excludes') as mock_excludes:
      call_command('runserver', '--asgi', '--noreload')
      mock_excludes.assert_not_called()
    self.assertEqual(mock.run.call_args.kwargs['reload_excludes'], [])
    # def testaa_runserver_asgi_noreload_ei_skannaa_gitignorea

  # class Runserver
