# Stockarc Pilot by Hadi Labs

Free inventory planning for retailers and wholesalers. [Explore the project and request a walkthrough](https://ayyanshafique2714895-lgtm.github.io/AI-Inventory-Forecasting-System/).

Choose **Explore sample data** to review 15 simulated products, change reorder assumptions and compare forecasts over 7, 30 and 90 days. No orders are placed. No business accounts or uploads are enabled in the public preview.

## Local development
Use Python 3.13 in a virtual environment.

    python -m pip install -r requirements.txt
    python -m streamlit run app.py
    python test_pilot.py
    python smoke.py

The invitation-only code path requires managed Google OAuth credentials, an explicit invitation list, a separate encryption key and private persistent storage. Leave pilot.enabled false or unset on ephemeral hosts. Keep secrets outside source control. The automated checks use temporary records and mock identity claims. Business outcomes have not been validated.

For hosted staging, use a dedicated PostgreSQL database with schema.sql and a runtime role limited to SELECT, INSERT, UPDATE and DELETE on that table. Use the database_url setting under pilot in the host secret manager instead of a local volume. Never commit credentials. Test in staging with simulated data before enabling invitations. Run python test_cloud.py for a simulated adapter test. This does not test a hosted database.
