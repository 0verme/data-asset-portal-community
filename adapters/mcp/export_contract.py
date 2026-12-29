"""Build-time only. Run with the Core environment, never from the adapter."""
import json
import sys
from pathlib import Path

from backend.app.fastapi.open_catalog import create_open_catalog

TARGET = Path(__file__).with_name('tools.json')
ROUTES = {
    'get_health_summary': ('/open/v1/health/summary', 'Summarize metadata checks within the reviewed catalog grants only.'),
    'list_health_issues': ('/open/v1/health/issues', 'Page through verified findings in one approved module.'),
    'get_health_evidence': ('/open/v1/health/evidence', 'Verify one finding and its separately authorized downstream impact.'),
    'search_assets': ('/open/v1/assets/search', 'Search approved tables by keyword or domain.'),
    'get_table_schema': ('/open/v1/tables/{assetId}/schema', 'Read one page of approved fields.'),
    'get_metric_definition': ('/open/v1/metrics/{metricId}/definition', 'Read a reviewed metric UUID, formula and source page.'),
    'get_table_lineage': ('/open/v1/tables/{assetId}/lineage', 'Read approved ACTIVE table lineage, optionally pinned to a snapshot.'),
    'submit_health_report': ('/open/v1/health/reports', 'Validate approved checks and preview a report. Set dryRun=false only to persist it.'),
    'submit_health_todos': ('/open/v1/health/todos', 'Preview or create governance todos for selected report positions. Writes require dryRun=false.'),
    'get_health_results': ('/open/v1/health/results', 'Recheck approved report positions and read remediation status without changing it.'),
}


def export():
    api = create_open_catalog(None, None, None, inherited_unix=True, enable_governance_writes=True).openapi()
    models = api['components']['schemas']
    tools = {}
    for name, (path, description) in ROUTES.items():
        op = api['paths'][path]
        if 'post' in op:
            op = op['post']
            schema = op['requestBody']['content']['application/json']['schema']
            props, required = schema['properties'], schema['required']
        else:
            op = op['get']
            props = {p['name']: p['schema'] for p in op.get('parameters', [])}
            required = [p['name'] for p in op.get('parameters', []) if p['required']]
        if required or path.startswith('/open/v1/health/'):
            props['catalogId'] = models['TableRef']['properties']['catalogId']
            required.append('catalogId')
        if 'metricId' in props:
            props['metricId'] = {**props['metricId'], 'maxLength': 36}
        if 'assetId' in props:
            props['assetId'] = models['TableRef']['properties']['assetId']
        definitions = {}

        def local(obj):
            if isinstance(obj, list):
                return [local(value) for value in obj]
            if not isinstance(obj, dict):
                return obj
            if '$ref' in obj:
                key = obj['$ref'].removeprefix('#/components/schemas/')
                definitions[key] = local(models[key])
                return {'$ref': '#/$defs/' + key}
            return {k: local(v) for k, v in obj.items() if k != 'title'}

        branches = []
        for response in op['responses'].values():
            branch = local(response['content']['application/json']['schema'])
            if branch not in branches:
                branches.append(branch)
        tools[name] = dict(path=path, description=description, inputSchema=dict(
            type='object', properties=props, required=required, additionalProperties=False),
            outputSchema={'type': 'object', 'required': ['ok'], 'oneOf': branches, '$defs': definitions})
        if 'post' in api['paths'][path]:
            tools[name]['method'] = 'POST'
    search = tools['search_assets']['inputSchema']
    for key in ('q', 'domain'):
        search['properties'][key]['pattern'] = r'\S'
    search['anyOf'] = [{'required': [k], 'properties': {k: {'type': 'string', 'pattern': r'\S'}}}
                       for k in ('q', 'domain')]
    return json.dumps(tools, ensure_ascii=False, indent=2) + '\n'


if __name__ == '__main__':
    if '--check' in sys.argv:
        sys.exit(0 if TARGET.read_text() == export() else 'MCP schemas differ from machine OpenAPI')
    TARGET.write_text(export())
