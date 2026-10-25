"""Bridge spec for developer_intent."""


def _route_identity(module, params):
    body = params.get('body')
    params['route_from_body'] = isinstance(body, dict) and body.get('earendel_route') is params.get('route')


SPEC = {
    'functions': ['_text', 'normalize_developer_intent', '_current', '_branch_users', '_source_only',
                  '_excluded', 'migration_requested', 'source_verification_requested', '_selection_intent',
                  '_explicit', '_contract', 'route_of', '_clarifies', '_routed_contract',
                  '_continued_project', '_routed_request', 'developer_request', 'developer_instruction'],
    'state': ['_ROUTES'],
    'hooks': {'_clarifies': _route_identity, '_routed_request': _route_identity},
    'tests': ['test_developer_intent', 'test_developer_routing', 'test_chat_agent',
              'test_developer_migration_contract', 'test_file_actions'],
}
