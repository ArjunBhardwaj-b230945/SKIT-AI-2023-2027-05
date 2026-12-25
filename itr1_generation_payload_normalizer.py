"""Conservatively normalize common frontend aliases; never infer values."""
from typing import Any, Mapping
TOP={"assessment_year":("assessment_year","assessmentYear","ay"),"financial_year":("financial_year","financialYear","fy")}
PERSONAL={"pan":("pan","PAN","taxpayer_pan"),"full_name":("full_name","fullName","name"),"date_of_birth":("date_of_birth","dateOfBirth","dob")}
FINANCE={"gross_salary":("gross_salary","grossSalary"),"taxable_salary":("taxable_salary","taxableSalary"),"salary_tds":("salary_tds","salaryTds","tds")}
def _map(source, aliases):
    result={}
    for target, keys in aliases.items():
        for key in keys:
            if key in source: result[target]=source[key]; break
    return result
def normalize_generation_payload(payload: Mapping[str, Any]):
    if not isinstance(payload,Mapping): raise TypeError("payload must be a mapping")
    person=payload.get("taxpayer"); finance=payload.get("financial_data",payload.get("financialData"))
    warnings=[]
    if not isinstance(person,Mapping): warnings.append("taxpayer object absent or invalid"); person={}
    if not isinstance(finance,Mapping): warnings.append("financial_data object absent or invalid"); finance={}
    result={"assessment_year":None,"financial_year":None,"taxpayer":_map(person,PERSONAL),"financial_data":_map(finance,FINANCE),"normalization_warnings":warnings}
    result.update(_map(payload,TOP))
    return result
