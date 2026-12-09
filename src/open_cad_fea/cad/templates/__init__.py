"""Parametric structural CAD templates."""

from open_cad_fea.cad.templates.cantilever_fixture import (
    CantileverFixtureParams,
    build_cantilever_fixture,
    cantilever_fixture_surface_rules,
)
from open_cad_fea.cad.templates.l_bracket import (
    LBracketParams,
    build_l_bracket,
    l_bracket_surface_rules,
)
from open_cad_fea.cad.templates.reducer_flange import (
    ReducerFlangeParams,
    build_reducer_flange,
    reducer_flange_surface_rules,
)

__all__ = [
    "CantileverFixtureParams",
    "LBracketParams",
    "ReducerFlangeParams",
    "build_cantilever_fixture",
    "build_l_bracket",
    "build_reducer_flange",
    "cantilever_fixture_surface_rules",
    "l_bracket_surface_rules",
    "reducer_flange_surface_rules",
]
