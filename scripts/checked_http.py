"""Reject ambiguous HTTP response framing on every maintenance request."""
from urllib.error import URLError
from urllib.request import BaseHandler, build_opener as _build_opener


class _CheckLength(BaseHandler):
    # Run before HTTPErrorProcessor dispatches redirects and error handlers.
    handler_order = 400

    def http_response(self, request, response):
        lengths = response.headers.get_all('Content-Length', [])
        if lengths:
            value = lengths[0].strip(' \t')
            # Require a single decimal field. Do not choose a length from a
            # repeated or comma-joined header, even when the values agree.
            if (len(lengths) != 1 or not value.isascii() or not value.isdecimal()
                    or 'Transfer-Encoding' in response.headers):
                response.close()
                raise URLError('Invalid or ambiguous HTTP response length')
        return response

    https_response = http_response


def build_opener(*handlers):
    return _build_opener(_CheckLength(), *handlers)


def urlopen(request, *, timeout):
    return build_opener().open(request, timeout=timeout)
