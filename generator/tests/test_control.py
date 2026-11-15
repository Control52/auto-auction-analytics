import json
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from auction_gen.control import ControlServer, GeneratorStatus


def test_http_status_rate_validation_and_stop():
    status = GeneratorStatus(100)
    stop = threading.Event()
    server = ControlServer(status, "127.0.0.1", 0, stop_event=stop).start()
    url = f"http://127.0.0.1:{server._server.server_port}"
    try:
        with urlopen(url + "/rate") as result:
            assert json.load(result)["batch_size"] == 100
        request = Request(url + "/rate", data=b'{"batch_size": 250}', method="POST")
        with urlopen(request) as result:
            assert json.load(result)["batch_size"] == 250
        with pytest.raises(HTTPError) as error:
            urlopen(Request(url + "/rate", data=b'{"batch_size": 0}', method="POST"))
        assert error.value.code == 400
        with urlopen(Request(url + "/stop", data=b"{}", method="POST")):
            assert stop.is_set()
    finally:
        server.stop()
