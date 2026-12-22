# Bride and Tribe

Website and appointment booking for a bridal atelier in Nairobi. Flask backend, static frontend.

## Run locally

Put `JWT_SECRET` and `ADMIN_PASSWORD` in a `.env` file at the project root, then:

    python3 -m venv backend/.venv
    backend/.venv/bin/pip install -r backend/requirements.txt
    ./demo.sh

The site is at http://localhost:5500 and the staff bookings page at http://localhost:5500/admin.html.
Local data is kept in `backend/brideandtribe.db`.

Tests: `cd backend && .venv/bin/python -m unittest discover tests`

After changing Tailwind classes, rebuild the CSS with the command in `tailwind.config.js`.

## Deploy

`render.yaml` describes the live site: a free Render web service that uses a Supabase Postgres database.

1. In Supabase, open Connect and copy the **Session pooler** connection string (Render cannot reach
   the direct one). Put the database password in it.
2. In Render, choose New > Blueprint, pick this repository, and paste the string as `DATABASE_URL`.
   It also asks for the two booking alert settings below.
3. Render generates `ADMIN_PASSWORD`. Find it under the service's Environment tab.

## Booking alerts

Each new appointment request is emailed to `ALERT_EMAIL` through [Resend](https://resend.com).

1. Sign up to Resend **with the `ALERT_EMAIL` address**. Until a domain is verified there, Resend
   only delivers to the account's own address.
2. Create an API key with sending access and set it as `RESEND_API_KEY` in Render.

To send from your own domain, verify it in Resend and set `ALERT_FROM`. If an email fails, the
request is still saved and shown on the staff page, and the reason is in the Render logs.

## Payments

M-Pesa is off unless `PAYMENTS_ENABLED=true`. Turning it on for real customers needs production
Daraja keys: `DARAJA_ENV=production`, `DARAJA_CONSUMER_KEY`, `DARAJA_CONSUMER_SECRET`,
`DARAJA_SHORTCODE`, `DARAJA_PASSKEY`, and
`DARAJA_CALLBACK_URL=https://<live address>/api/mpesa/callback`.
