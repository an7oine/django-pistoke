from pathlib import Path
import sys

import aiohttp

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.http import HttpResponse
from django.test.utils import override_settings
from django.urls import path
from django.utils.decorators import method_decorator

from pistoke.nakyma import WebsocketNakyma
from pistoke.protokolla import WebsocketProtokolla
from pistoke.testaus import WebsocketLiveServerTestCase


class Nakyma(WebsocketNakyma):

  async def get(self, request):
    # pylint: disable=unused-argument
    return HttpResponse('leimaus')

  @method_decorator(WebsocketProtokolla)
  async def websocket(self, request):
    # pylint: disable=arguments-differ
    async for sanoma in request:
      await request.send(sanoma)

  # class Nakyma


urlpatterns = [path('nakyma/', Nakyma.as_view())]


@override_settings(ROOT_URLCONF=__name__)
class LiveServer(WebsocketLiveServerTestCase):
  # pylint: disable=unused-variable

  databases = set()

  async def testaa_get(self):
    ''' Toimiiko HTTP GET -pyyntö? '''
    async with aiohttp.ClientSession() as session:
      async with session.get(self.live_server_url + '/nakyma/') as pyynto:
        self.assertEqual(await pyynto.text(), 'leimaus')
        # async with session.ws_connect
      # async with aiohttp.ClientSession as session
    # async def testaa_get

  async def testaa_websocket(self):
    ''' Toimiiko Websocket-pyyntö? '''
    async with aiohttp.ClientSession() as session:
      async with session.ws_connect(
        self.live_server_url + '/nakyma/'
      ) as websocket:
        await websocket.send_str(sanoma := 'tuli')
        msg = await websocket.receive_str()
        self.assertEqual(msg, sanoma)
        # async with session.ws_connect
      # async with aiohttp.ClientSession as session
    # async def testaa_websocket

  # class Testaus


@override_settings(
  ROOT_URLCONF=__name__,
  STATIC_URL='/static',
  STATICFILES_DIRS=[Path(sys.modules[__name__].__file__).parent],
)
class StaticLiveServer(
  StaticLiveServerTestCase,
  WebsocketLiveServerTestCase,
):

  databases = set()

  async def testaa_static(self):
    ''' Löytääkö /static/-pyyntö (vain) olemassaolevan tiedoston? '''
    async with aiohttp.ClientSession() as session:
      async with session.get(
        self.live_server_url + '/static/eiole.txt'
      ) as static:
        self.assertEqual(static.status, 404)
      async with session.get(
        self.live_server_url + '/static/testaa_liveserver.py'
      ) as static:
        self.assertEqual(static.status, 200)
        # async with session.get
      # async with aiohttp.ClientSession as session
    # async def testaa_static

  # class StaticLiveServer
