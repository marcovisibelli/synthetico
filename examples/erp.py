"""ERP example: employees plus their expense reimbursements (one-to-many).

    python examples/erp.py [output_dir]
"""

import datetime
import sys
from pathlib import Path

from synthetico import RuleEngine

EMPLOYEES = {
    "name": "employee_table",
    "columns": [
        {"type": "context", "entity": "country", "name": "main_country"},
        {"type": "choice_stat", "name": "gender", "range": [("M", 0.5), ("F", 0.5)]},
        {"type": "choice", "entity": "name", "name": "name"},
        {"type": "choice", "entity": "surname", "name": "surname"},
        {"type": "function", "entity": "email", "name": "email"},
        {"type": "phone_number", "name": "phone number", "pattern": "+011-XX-XXX-XXX"},
        {"type": "progressive", "entity": "id_employ", "name": "id", "index_start": 100},
        {"type": "progressive", "entity": "id_employ2", "name": "employeed_id", "index_start": 1500},
        {"type": "random_range", "name": "seniority", "range": (1, 10)},
        {"type": "random_range", "name": "Age", "range": (26, 55)},
        {"type": "choice_stat", "name": "Division", "range": [
            ("Engineering", 0.3), ("Consulting", 0.2), ("Marketing", 0.2),
            ("Sales", 0.2), ("Other", 0.03), ("Executive", 0.07)]},
    ],
}
EMPLOYEE_CONTEXT = {
    "country": [("es", 0.2), ("uk", 0.2), ("fr", 0.2), ("it", 0.2), ("gr", 0.2)],
    "company": "happycompany",
}

REIMBURSEMENTS = {
    "name": "reimbourse",
    "columns": [
        {"type": "context", "entity": "name", "name": "name"},
        {"type": "context", "entity": "surname", "name": "surname"},
        {"type": "context", "entity": "id", "name": "Emploeyy_id"},
        {"type": "context", "entity": "country", "name": "country"},
        {"type": "progressive", "entity": "prog_id", "name": "id", "index_start": 9000},
        {"type": "rand_date", "name": "Date", "range": (datetime.date(2017, 1, 1), datetime.date(2017, 12, 31))},
        {"type": "delta_date", "entity": "Date", "name": "Date payment", "range": (3, 8)},
        {"type": "choice_stat", "name": "Type", "range": [
            ("Restaurant", 0.3), ("Hotels", 0.3), ("Taxi", 0.3), ("Honorarium", 0.03), ("Others", 0.07)]},
        {"type": "choice_range", "entity": "Amount_reimbourse", "name": "Amount"},
        {"type": "choice", "entity": "currency", "name": "currency"},
        {"type": "choice", "entity": "city", "name": "City"},
        {"type": "fix_value", "name": "Role", "value": "Sales rep"},
    ],
}
REIMBURSEMENT_CONTEXT = {
    "country": [("uk", 0.2), ("fr", 0.4), ("it", 0.4)],  # country of travel
    "number": [(30, 0.2), (176, 0.1), (104, 0.6)],      # expenses per employee
}


def main(out_dir: str = "data/ERP") -> None:
    engine = RuleEngine(seed=42)
    employees = engine.generate(1200, EMPLOYEES, EMPLOYEE_CONTEXT)
    expenses = engine.expand(employees, REIMBURSEMENTS, REIMBURSEMENT_CONTEXT)

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    employees.to_csv(out / "employee_table.csv", index=False)
    expenses.to_csv(out / "reimbourse.csv", index=False)
    print(employees.head(), f"\n{len(employees):,} employees", sep="\n")
    print(expenses.head(), f"\n{len(expenses):,} reimbursements", sep="\n")


if __name__ == "__main__":
    main(*sys.argv[1:])
