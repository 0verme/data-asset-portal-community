"""Keep public Demo application requests out of a pending deployment."""

import os
from pathlib import Path

from starlette.responses import JSONResponse


class DemoDeploymentGate:
    def __init__(self, app, marker):
        self.app = app
        self.marker = marker

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'http' and not (
            scope['method'] in {'GET', 'HEAD'}
            and scope['path'] in {'/api/version', '/api/capabilities'}
        ):
            try:
                self.marker.lstat()
            except FileNotFoundError:
                pass
            else:
                response = JSONResponse(
                    {'error': {'code': 'DEMO_DEPLOYMENT_IN_PROGRESS',
                               'message': 'Demo deployment in progress'}}, status_code=503,
                    headers={'Cache-Control': 'no-store', 'X-DAP-Demo-Deployment': 'frozen'},
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


def gate_public_demo(app):
    from backend.app.db.facade import get_db_profile

    if os.environ.get('ASSET_DB_PROFILE', '').strip() != 'public_demo':
        return app
    config = get_db_profile('public_demo')
    if config['type'] != 'sqlite' or config['database'] == ':memory:':
        return app
    database = Path(config['database']).resolve()
    return DemoDeploymentGate(app, database.with_name(database.name + '.deploying'))
