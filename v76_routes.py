# -*- coding: utf-8 -*-
"""v7.6 Flask Blueprint：/api/v76/*（与旧 /api/* 完全隔离，不修改旧路由）。"""
from __future__ import annotations

from flask import Blueprint, jsonify, request


def _svc():
    import v76_service
    return v76_service.get_service()


def _safe(fn, *args, **kwargs):
    try:
        return jsonify(fn(*args, **kwargs))
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)[:200]})


def register(app):
    bp = Blueprint("v76_api", __name__, url_prefix="/api/v76")

    @bp.route("/bootstrap", methods=["GET"])
    def api_bootstrap():
        return _safe(_svc().bootstrap)

    @bp.route("/settings", methods=["POST"])
    def api_settings():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().update_settings, data)

    @bp.route("/ui_state", methods=["GET"])
    def api_ui_state_get():
        return _safe(_svc().get_ui_state)

    @bp.route("/ui_state", methods=["POST"])
    def api_ui_state_save():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().save_ui_state, data)

    @bp.route("/storage_setup", methods=["POST"])
    def api_storage_setup():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().complete_storage_setup, data)

    @bp.route("/regions", methods=["POST"])
    def api_regions():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().regions_payload, data)

    @bp.route("/preview", methods=["POST"])
    def api_preview():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().preview, data)

    @bp.route("/preview/start", methods=["POST"])
    def api_preview_start():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().preview_start, data)

    @bp.route("/preview/status", methods=["GET"])
    def api_preview_status():
        return _safe(_svc().preview_status)

    @bp.route("/preview/stop", methods=["POST"])
    def api_preview_stop():
        return _safe(_svc().preview_stop)

    @bp.route("/start", methods=["POST"])
    def api_start():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().start, data)

    @bp.route("/stop", methods=["POST"])
    def api_stop():
        return _safe(_svc().stop)

    @bp.route("/status", methods=["GET"])
    def api_status():
        try:
            page = int(request.args.get("page", 1))
        except Exception:
            page = 1
        try:
            page_size = int(request.args.get("page_size", 3))
        except Exception:
            page_size = 3
        try:
            log_from = int(request.args.get("log_from", 0))
        except Exception:
            log_from = 0
        return _safe(_svc().status, page, page_size, log_from)

    @bp.route("/checkpoints/clear", methods=["POST"])
    def api_checkpoints_clear():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().checkpoints_clear, data)

    @bp.route("/retry_failed", methods=["POST"])
    def api_retry_failed():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().retry_failed, data)

    @bp.route("/probe", methods=["POST"])
    def api_probe():
        return _safe(_svc().probe)

    @bp.route("/history", methods=["GET"])
    def api_history():
        return _safe(_svc().history)

    @bp.route("/history/rerun", methods=["POST"])
    def api_history_rerun():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().rerun_history, data)

    @bp.route("/history/delete", methods=["POST"])
    def api_history_delete():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().history_delete, data)

    @bp.route("/history/clear", methods=["POST"])
    def api_history_clear():
        return _safe(_svc().history_clear)

    @bp.route("/open_path", methods=["POST"])
    def api_open_path():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().open_path, data)

    @bp.route("/pick_dir", methods=["POST"])
    def api_pick_dir():
        return _safe(_svc().pick_dir)

    @bp.route("/diagnostics", methods=["POST"])
    def api_diagnostics():
        return _safe(_svc().diagnostics)

    @bp.route("/export_retry", methods=["POST"])
    def api_export_retry():
        return _safe(_svc().export_retry)

    @bp.route("/check_update", methods=["POST"])
    def api_check_update():
        return _safe(_svc().check_update)

    @bp.route("/update/download", methods=["POST"])
    def api_update_download():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().download_update, data)

    @bp.route("/update/apply", methods=["POST"])
    def api_update_apply():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().apply_update, data)

    @bp.route("/call_tip", methods=["GET"])
    def api_call_tip():
        return _safe(_svc().get_call_tip)

    @bp.route("/call_tip/save", methods=["POST"])
    def api_call_tip_save():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().save_call_tip, data)

    @bp.route("/scripts", methods=["GET"])
    def api_scripts():
        return _safe(_svc().list_scripts)

    @bp.route("/scripts/save", methods=["POST"])
    def api_scripts_save():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().save_script, data)

    @bp.route("/scripts/delete", methods=["POST"])
    def api_scripts_delete():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().delete_script, data)

    @bp.route("/vault", methods=["GET"])
    def api_vault():
        return _safe(_svc().list_vault)

    @bp.route("/vault/save", methods=["POST"])
    def api_vault_save():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().save_vault, data)

    @bp.route("/vault/delete", methods=["POST"])
    def api_vault_delete():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().delete_vault, data)

    @bp.route("/monitor/start", methods=["POST"])
    def api_monitor_start():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().monitor_start, data)

    @bp.route("/monitor/stop", methods=["POST"])
    def api_monitor_stop():
        data = request.get_json(silent=True) or {}
        return _safe(_svc().monitor_stop, data)

    app.register_blueprint(bp)
    return bp
