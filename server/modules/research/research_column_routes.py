"""Owner-scoped non-Bar installation metadata for the shared research editor.

Submission remains POST /api/runs with the ordinary frozen factor configuration.
No source module/path is accepted from the browser.
"""
from flask import jsonify, request
from server.modules.research import research_bp
from server.services.session_runtime import require_user


@research_bp.get('/api/test-authoring/research-column-sources')
def research_column_sources():
    from sources.research import offers
    return jsonify({'sources': offers(require_user())})
