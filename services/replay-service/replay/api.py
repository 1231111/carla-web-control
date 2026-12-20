"""The public surface of this internal service contains GET routes only."""
from cluster_runtime.data_http import add_read_routes
from cluster_runtime.transport import service_app
from .application import configured_reader


def create_app():
    token, reader = configured_reader()
    app = service_app("replay", token, ready=reader.ready)
    add_read_routes(app, reader)
    return app
