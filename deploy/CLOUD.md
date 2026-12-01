# Cloud deployment for 24/7 complaint intake

Run the Docker Compose package on a company-approved Linux cloud server and store its data in managed PostgreSQL. Keep both services running continuously. Choose the region and retention period with the team responsible for customer data. Use sample complaints until the company approves the environment for real customer information.

## Bring the site online

1. Install Docker Engine and the Compose plugin on the cloud server. Keep SSH restricted to the deployment operator. Allow public TCP 80 and 443 in the provider firewall for Caddy.
2. Point your public support hostname at the server's static IP. Only add an IPv6 record if the server is reachable on IPv6.
3. Copy the deployment package to the server. Run the commands from the folder containing `compose.yaml`.

   ```sh
   umask 077
   cp -n .env.example .env
   docker run --rm python:3.12-slim python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```

4. Set `SUPPORT_HOST` to your hostname and `DJANGO_SECRET_KEY` to that generated key in `.env`. Configure `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, and `DEFAULT_FROM_EMAIL` for an SMTP provider supporting STARTTLS. The web app uses SMTP to send password setup links. Keep the file private and preserve it across updates.
5. Provision a managed PostgreSQL database. Restrict access to the app server using a private network or a provider firewall. Set `DATABASE_URL` in the server's private `.env` to the provider's PostgreSQL URL with `sslmode=verify-full` and the provider's trusted CA. For a publicly trusted certificate, use `sslrootcert=system`. For a private CA, mount the provider's CA file read-only in each enabled Django service and use its container path as `sslrootcert`. Keep credentials out of Git. For an existing deployment, transfer and verify the SQLite records using the steps below before starting traffic.
6. For a fresh database, start the site, then create the admin account once the web service is running.

   ```sh
   docker compose up -d --build
   docker compose logs --tail=50 web proxy
   docker compose exec web python manage.py createsuperuser --noinput --username yourname@gmail.com --email yourname@gmail.com
   ```

7. Open `/admin/login/` on the HTTPS site and request a password setup link for your Gmail address. Sign in after choosing your app password. Use **Manage accounts** to add an employee's Gmail address and have them request their own setup link from `/employee/login/`. Submit a sample complaint, verify it appears in the admin queue, complete it through the employee account, and check the admin work history.

Share the root URL with customers. Give staff only the relevant login URLs, `/admin/login/` and `/employee/login/`. Each staff member uses an individual account.

## Protect and preserve the data

- Django runs behind Caddy with debug mode off. The database and application port are private to the server. Caddy provides public HTTPS.
- Enable automated PostgreSQL backups and point-in-time recovery. Enable deletion protection and keep an encrypted backup in separate storage with separate access controls. Restore to a separate database periodically and verify that complaints, photos, and staff accounts are recoverable. Backup retention and recovery points determine how much recent data you can recover.
- Monitor the public form with an external HTTPS availability check. Review storage space and backup results. A single server can still have outages during maintenance or provider incidents.
- Use the [SMS instructions](README.md#3-enable-completion-sms) if needed. Verify delivery using a test number before enabling customer use.

## Move existing SQLite records to PostgreSQL

Stop the web app and notification workers during the transfer so the source data cannot change. Keep a verified SQLite backup in private storage outside the old machine. A fixture also contains private customer information and account password hashes. Create it with restricted file permissions and transfer it over an encrypted connection if the original host and cloud server differ.

For a native install, run the export from the original checkout with `DATABASE_URL` unset and `DJANGO_DB_PATH` pointing to the existing SQLite file. For an existing Compose install, run the command below on the original host, where the existing SQLite volume is attached.

```sh
umask 077
docker compose --profile sms --profile email stop web sms email
docker compose run --rm --no-deps -T -e DATABASE_URL= web \
  python manage.py dumpdata --all --natural-foreign \
  --exclude contenttypes --exclude auth.permission > support-transfer.json
```

For a native install, use the same `manage.py dumpdata` arguments with the original environment's Python. The export keeps primary keys, including complaint reference numbers. Built-in content types and permissions are created by Django migrations.

On the cloud server, build the updated image and import into a fresh, empty PostgreSQL database before creating accounts or accepting traffic:

```sh
docker compose build web
docker compose run --rm --no-deps -T web python manage.py migrate --noinput
docker compose run --rm --no-deps -T web \
  python manage.py loaddata --format=json - < support-transfer.json
```

Compare record counts and verify staff sign-in, complaint references, work history, and photo downloads before reopening intake or restarting notification workers. Retain the original SQLite backup until you verify the transfer and a PostgreSQL restore. Keep one writable production database after the cutover.
