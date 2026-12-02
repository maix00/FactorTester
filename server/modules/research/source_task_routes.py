"""Authenticated business-port projection; Manager exposes the same contract."""
from flask import jsonify,request
from server.modules.research import research_bp
from server.services.session_runtime import require_user
from server.jobs.source_tasks.api import BASE,dispatch


@research_bp.route(BASE,methods=['GET'])
@research_bp.route(BASE+'/runs',methods=['POST'])
@research_bp.route(BASE+'/schedules',methods=['GET','POST'])
def source_task_api():
    try:
        value,status=dispatch(request.method,request.path,require_user(),request.get_json(silent=True))
        return jsonify(value),status
    except PermissionError:return jsonify(success=False,error='verified source owner required'),403
    except (ValueError,KeyError,TypeError)as exc:return jsonify(success=False,error=str(exc)),400
