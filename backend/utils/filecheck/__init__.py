"""FileCheck — metadata reconciliation core (ls / NetBackup compare engine).

Ported from the standalone FileCheck app. Pure functions: text in → Pydantic out,
no DB/auth coupling. The compare endpoint (api/filecheck.py) is stateless.
"""
