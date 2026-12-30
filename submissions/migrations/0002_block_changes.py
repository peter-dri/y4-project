from django.db import migrations

CREATE = """
CREATE FUNCTION submissions_block_changes() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% rows cannot be changed or deleted', TG_TABLE_NAME;
END $$;
"""
DROP = "DROP FUNCTION submissions_block_changes();"


def trigger_sql(table):
    create = f"""
        CREATE TRIGGER block_changes BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION submissions_block_changes();
        CREATE TRIGGER block_truncate BEFORE TRUNCATE ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION submissions_block_changes();
    """
    drop = f"DROP TRIGGER block_changes ON {table}; DROP TRIGGER block_truncate ON {table};"
    return migrations.RunSQL(create, drop)


class Migration(migrations.Migration):
    dependencies = [("submissions", "0001_initial")]

    operations = [
        migrations.RunSQL(CREATE, DROP),
        trigger_sql("submissions_submissionrecord"),
        trigger_sql("submissions_purgerecord"),
    ]
