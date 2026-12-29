"""Business glossary routes."""

from fastapi import APIRouter, Depends

from backend.app.api.schemas import GlossaryCreateRequest
from backend.app.security.auth import get_current_user, require_admin
from backend.app.services.glossary_service import get_glossary_items, save_glossary_term

router = APIRouter(prefix="/api/glossary", tags=["glossary"])


@router.get("")
def get_glossary(_user: dict[str, str] = Depends(get_current_user)):
    return get_glossary_items()


@router.post("")
def create_glossary(
    req: GlossaryCreateRequest,
    admin: dict[str, str] = Depends(require_admin),
):
    return save_glossary_term(req.term, req.definition, req.sql_formula, admin["email"])
