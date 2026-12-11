"""Lightweight HTTP evaluation API exposing guarded open-cad-fea benchmark tools for n8n & external orchestrators."""

from open_cad_fea.api.server import create_eval_server, run_eval_server

__all__ = ["create_eval_server", "run_eval_server"]
