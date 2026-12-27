# Warranty PDF delivery

Set secrets in the Railway production **zebaz-ppf-warranty** service under Variables. Never store values in the repository. Each channel is independent. Apply changes and let the service restart.

## Production setup

- Set a randomly generated, persistent `SESSION_SECRET` alongside `ADMIN_PASSWORD_HASH` and `DATABASE_URL` before deployment. Keep it private and stable across deploys to preserve sessions and gallery image URLs.
- Run `python test_app.py` with `TEST_DATABASE_URL` pointing to a disposable PostgreSQL database. GitHub Actions runs this test and builds the image. Enable Railway **Wait for CI** and require the **Warranty tests and image build** check on `zebaz-ppf-warranty`.
- Set the Railway deploy healthcheck to `/healthz`. Monitor it separately for ongoing availability. Enable PostgreSQL backups and verify a restore in a separate database.
- Admin sign-ins, certificate downloads, saved warranties, queued sends, archives, customer edits and expenses are recorded as event names and timestamps in `admin_audit`. The existing shared login cannot distinguish individual admins.

## Email
Verify a sender domain in Resend. Set `RESEND_API_KEY` to a sending key and `WARRANTY_FROM` to the verified sender address.

## WhatsApp
Connect the business number to Meta WhatsApp Cloud API. Create and approve a utility template with a **document header** and static body (no variables), for example “Your ZEBAZ PPF warranty certificate is attached.” Set the following variables.

- `WA_TOKEN` with whatsapp_business_messaging permission
- `WA_PHONE_ID` with the registered phone number ID
- `WA_TEMPLATE` with the approved template name
- `WA_LANGUAGE` with the exact approved language code

The template language is independent of the certificate language. Confirm customer opt-in and verify both destinations before selecting channels and saving. Use international numbers with country code or Iraqi 07XXXXXXXXX. The certificate contains the full VIN and service details. Never publish it in the gallery.

## Checking submissions
Refresh the admin page after saving. Accepted means provider acceptance only. Check the provider dashboard for actual delivery or bounce information. Check the logs at the provider before retrying an uncertain submission to avoid duplicates. Edit and select channels again to resend. No historical records are sent at setup.

For a live test use an authorized test recipient. Check both PDF attachments and confirm the VIN, coverage, dates, language and recipient. When no provider is configured, download the saved PDF or choose Share on compatible devices.
