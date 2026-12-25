"""Build a review package around a provisional draft and its reports."""
from copy import deepcopy
from typing import Any, Mapping
def create_review_package(draft: Mapping[str,Any], validation=None, provenance=None):
    if not isinstance(draft,Mapping): raise TypeError("draft must be a mapping")
    if validation is not None and not isinstance(validation,Mapping): raise TypeError("validation must be a mapping or None")
    if provenance is not None and not isinstance(provenance,Mapping): raise TypeError("provenance must be a mapping or None")
    validation=dict(validation or {}); provenance=dict(provenance or {})
    sections=draft.get("sections")
    if not isinstance(sections,Mapping): sections={}
    return {"draft_type":draft.get("draft_type","provisional_itr1"),"assessment_year":draft.get("assessment_year"),
      "draft_status":"review_required","sections":deepcopy(dict(sections)),"validation":deepcopy(validation),
      "provenance":deepcopy(provenance),"review_summary":{"validation_status":validation.get("status","not_provided"),
      "review_required":True,"source_review_required":provenance.get("review_required",True)},
      "is_final_return":False,"submission_enabled":False}
