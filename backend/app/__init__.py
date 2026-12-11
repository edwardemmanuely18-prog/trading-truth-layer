"""Trading Truth Layer backend application package.

This explicit package marker keeps Python and pytest imports anchored to the
canonical ``app.*`` namespace. Without it, pytest can treat ``app/services``
as a top-level ``services`` package and load ORM modules a second time,
registering duplicate SQLAlchemy tables in the shared metadata.
"""
