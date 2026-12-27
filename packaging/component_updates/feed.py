"""Read release files from the Unhinged repository or an offline release directory."""

from contextlib import contextmanager
import http.client
import os
import stat
import urllib.error
import urllib.parse
import urllib.request

from .manifest import COMPONENTS, require

REPOSITORY = '/theApparatus/k2-unhinged/releases/'
BASE = 'https://github.com' + REPOSITORY + 'latest/download/'
FILES = {'components.json', 'components.json.sig'} | {name + '.tar.gz' for name in COMPONENTS}


class ReleaseUnavailable(ValueError):
    """There is no eligible release. Wait for the normal check interval."""


class ReleaseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urllib.parse.urlsplit(newurl)
        github = url.netloc == 'github.com' and url.path.startswith(REPOSITORY + 'download/')
        storage = url.netloc == 'release-assets.githubusercontent.com'
        require(url.scheme == 'https' and (github or storage), 'Unexpected component download redirect')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


@contextmanager
def github(name):
    require(name in FILES, 'Unexpected release file')
    opener = urllib.request.build_opener(ReleaseRedirect())
    try:
        with opener.open(BASE + name, timeout=20) as response:
            require(response.status == 200, 'Unexpected component download status')
            yield response
    except urllib.error.HTTPError as error:
        error.close()
        error_type = ReleaseUnavailable if error.code in (404, 410) else ValueError
        raise error_type(f'Cannot fetch {name} (HTTP {error.code})') from None
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError):
        raise ValueError(f'Cannot download {name}. Check the network and try again.') from None


def offline(directory):
    def open_asset(name):
        require(name in FILES, 'Unexpected release file')
        fd = os.open(directory / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            raise ValueError('Expected a regular release file')
        return os.fdopen(fd, 'rb')
    return open_asset
