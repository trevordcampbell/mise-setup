from email.message import Message
from io import BytesIO
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import BaseHandler, Request
from urllib.response import addinfourl

from scripts.checked_http import build_opener


class _Transport(BaseHandler):
    handler_order = 100

    def __init__(self, *responses):
        self.pending = list(responses)

    def http_open(self, req):
        return self.pending.pop(0)

    https_open = http_open


def response(*lengths, status=200, encoding=None):
    headers = Message()
    for length in lengths:
        headers['Content-Length'] = length
    if encoding:
        headers['Transfer-Encoding'] = encoding
    if status == 302:
        headers['Location'] = 'https://release.invalid/target'
    result = addinfourl(BytesIO(b'ok'), headers, 'https://release.invalid/', status)
    result.msg = 'Fixture'
    return result


class CheckedResponseTests(unittest.TestCase):
    def test_regular_responses_and_headers_only(self):
        for r in (response(), response('2'), response(encoding='chunked')):
            with build_opener(_Transport(r)).open('https://release.invalid/') as received:
                self.assertEqual(received.read(), b'ok')
        with build_opener(_Transport(response('234'))).open(
                Request('https://release.invalid/', method='HEAD')) as received:
            self.assertEqual(received.headers['Content-Length'], '234')

    def test_fail_closed_before_error_handlers_and_redirects(self):
        for scheme in ('http', 'https'):
            for r in (response('1', '2'), response('2', '2'), response('2, 3'), response('x'),
                      response('2', encoding='chunked'), response('2', '3', status=302),
                      response('2', '3', status=403)):
                with self.subTest(scheme=scheme, headers=r.headers.items(), code=r.code):
                    transport = _Transport(r, response('2'))
                    with self.assertRaisesRegex(URLError, 'ambiguous'):
                        build_opener(transport).open(scheme + '://release.invalid/')
                    self.assertTrue(r.closed)
                    self.assertEqual(len(transport.pending), 1)

    def test_redirect_target_checked_and_normal_http_errors_preserved(self):
        r = response('2', '3')
        with self.assertRaisesRegex(URLError, 'ambiguous'):
            build_opener(_Transport(response('2', status=302), r)).open('https://release.invalid/')
        self.assertTrue(r.closed)
        with self.assertRaises(HTTPError) as err:
            build_opener(_Transport(response('2', status=403))).open('https://release.invalid/')
        with err.exception as exc:
            self.assertEqual(exc.code, 403)
            self.assertEqual(exc.read(), b'ok')
