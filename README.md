# Stockarc Pilot by Hadi Labs

Free inventory planning for retailers and wholesalers. [Explore the project and request a walkthrough](https://ayyanshafique2714895-lgtm.github.io/AI-Inventory-Forecasting-System/).

Choose **Explore sample data** to review 15 simulated products, change reorder assumptions and compare forecasts over 7, 30 and 90 days. No orders are placed. [Sign up free](https://stockarc-pilot.streamlit.app/) with Google for a private workspace. One Google identity controls one workspace. Use separate identities for independent businesses. US eligibility is self-declared.

## Connect a USD Shopify store

1. Use a dedicated app in the same Shopify organization as your store. Ask your store administrator to install it with only `read_products` and `read_orders` and configure the required order data access. See [Shopify’s authentication guide](https://shopify.dev/docs/apps/build/authentication-authorization/access-tokens/client-credentials-grant).
2. Obtain a temporary Admin API token on your own computer. The optional [Python helper](merchant_token.py) sends the client secret directly to your store. Review the script, then run `python3 merchant_token.py` in a private terminal. Keep the terminal, token and clipboard private.
3. Sign in to Stockarc, open **Connect your Shopify store**, and enter the permanent myshopify.com domain and temporary access token. Never submit a Shopify password or client secret. Stockarc sends the token to the specified Shopify domain to verify the store and permissions.
4. Choose **Forecast** and a product with at least five daily records. Live sessions refresh every five minutes. Reconnect after signing out, session loss or token expiration. The separate hourly development job never syncs external merchants. A public Shopify App Store installation is not available.
5. Disconnect to remove the session connection. You can save an encrypted snapshot explicitly and remove saved sales in **Sales data**. Disconnecting does not revoke a token at Shopify. Protect any downloaded reports.

The importer uses up to 56 completed days of orders, with at most 500 active variants, 2,500 orders and 25 lines per order. It excludes test orders and canceled orders. List-price estimates may differ from collected revenue. Google handles sign-in. Streamlit processes sessions and Neon stores encrypted business names, planning settings and optional sales snapshots. Do not upload customer information.

## Local development
Use Python 3.13 in a virtual environment.

    python -m pip install -r requirements.txt
    python -m streamlit run app.py
    python test_pilot.py
    python smoke.py

The hosted app uses managed Google OAuth credentials, a separate encryption key and private persistent storage. Set pilot.open_signup to false to enforce the invitation list. Leave pilot.enabled false or unset on ephemeral hosts. Keep secrets outside source control. The automated checks use temporary records and mock identity claims. Business outcomes have not been validated.

For hosted staging, use a dedicated PostgreSQL database with schema.sql and a runtime role limited to SELECT, INSERT, UPDATE and DELETE on that table. Use the database_url setting under pilot in the host secret manager instead of a local volume. Never commit credentials. Test in staging with simulated data before enabling registration. Run python test_cloud.py for a simulated adapter test. This does not test a hosted database.
