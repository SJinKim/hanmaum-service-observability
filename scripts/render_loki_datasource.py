"""Create a protected runtime datasource document; never print or commit the result."""
def render(reader_password):
    if not isinstance(reader_password, str) or len(reader_password) < 40:
        raise ValueError('Dedicated strong reader credential required')
    return {'apiVersion': 1, 'datasources': [{
        'name': 'Azure PROD Logs', 'uid': 'loki-prod', 'type': 'loki', 'access': 'proxy',
        'url': 'https://grafana.st.hanmaum.de/azure-prod-logs', 'isDefault': False,
        'editable': False, 'basicAuth': True, 'basicAuthUser': 'azure-prod-reader',
        'secureJsonData': {'basicAuthPassword': reader_password.replace('$', '$$')},
        'jsonData': {'maxLines': 200, 'timeout': 30, 'httpMethod': 'GET'},
    }]}
