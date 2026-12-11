# BITMOI MED

BITMOI MED is a server-backed pharmacy management system for one pharmacy on a private network. It uses SQLite for durable transactions, individual staff accounts, server-enforced roles, CSRF protection, password hashing, session expiry, login lockout, and an audit log. It starts with an empty pharmacy database; there are no demo patients or stock balances.

## Local setup

Requirements: Windows and Python 3.12.

1. Run `setup.cmd` to create `.venv` and install the application dependencies.
2. Run `create_admin.cmd` in the pharmacy server folder. Create the first administrator with a unique username and a strong password of at least 12 characters. There are no default credentials.
3. Run `run_local.cmd`. On that computer, open <http://127.0.0.1:8080>.
4. Sign in as administrator, create individual staff accounts, add inventory and suppliers, then post opening stock through GRNs.

Local mode listens only on loopback and is not shared with other computers.

## Desktop app installation

Run `install_desktop_app.cmd` on the pharmacy computer. It installs BITMOI MED
for the current Windows user, creates Desktop and Start Menu shortcuts, and
stores the application database under `%LOCALAPPDATA%\BITMOI MED\Data`.

The desktop app starts the local server and opens BITMOI MED in an app-style
browser window. The server is available only on the computer where the app is
running. Use **Exit** in the desktop app window to stop the server. Run
`uninstall_desktop_app.cmd` to remove the app while keeping its database and
settings.

## Multi-computer private-network access (HTTPS required)

BITMOI MED is installed and stores its database only on the pharmacy server. Staff computers do not install Python, BITMOI MED, or Caddy; they use a browser and their own staff accounts. Do not expose Waitress or the Flask application directly to the LAN or internet.

For this server's current network (`192.168.3.190/24`):

1. In the router, reserve `192.168.3.190` for the pharmacy server so its address does not change. If the server address changes, update the hosts entries and firewall scope below.
2. On the server, run `start_lan.cmd` to open the Waitress backend and Caddy HTTPS proxy in separate windows. Keep both windows running while staff use the system. Waitress remains bound to loopback.
3. Allow inbound TCP `443` only from the pharmacy LAN subnet (`192.168.3.0/24`). Keep port `8080`, the Caddy admin endpoint, and the database inaccessible from other computers/networks.
4. On each authorized Windows staff computer, an administrator must edit `C:\Windows\System32\drivers\etc\hosts` as Administrator and add:

   ```text
   192.168.3.190 bitmoi-med.home.arpa
   ```

5. On the server, the public Caddy root certificate is normally at `%APPDATA%\Caddy\pki\authorities\local\root.crt`. Copy only `root.crt` to each staff computer using an administrator-controlled method. Import it into **Local Computer > Trusted Root Certification Authorities**. Never copy or distribute `root.key`; it is the private CA key and must stay protected on the server.
6. Staff open `https://bitmoi-med.home.arpa` in a browser and sign in with their individual accounts. Do not share administrator credentials.
7. Before using real patient records, verify the certificate, hosts mapping, router reservation, firewall scope, backups, access roles, and Uganda regulatory requirements.

The application defaults to secure, HTTP-only, SameSite=Strict session cookies. The local-only script disables the Secure cookie flag solely because loopback local testing uses HTTP. `BITMOI_SECRET_KEY` can be set by the service environment; otherwise a random key is created in `instance/secret_key`. Keep that file private and back it up securely with the database.

## Accounts and roles

- **Administrator:** all pharmacy records and account/role administration.
- **Manager:** operational records, reports, audit, and account viewing; cannot grant roles.
- **Pharmacist:** patient records, dispensing, sales, controlled-register access and inventory view. May dispense controlled items only with a prescription reference.
- **Inventory / Procurement Clerk:** medicine master, supplier, GRN and stock-adjustment workflows; no patient records or dispensing.
- **Cashier / Dispenser:** non-controlled dispensing, sales, patient workflow and inventory view. Controlled items are blocked server-side.

Every person must use an individual account. Administrators create/reset accounts with a temporary password; staff must change it at first sign-in. Account deactivation and permission checks are enforced on the server, not just hidden in the interface.

## Stock and record integrity

- Stock balance at hand is calculated from non-expired batch quantities and shown in inventory, dispensing, receipts, and reports.
- Dispensing supports multiple medicine lines per patient, records diagnosis/prescriber details and per-medicine directions, reserves stock in a database transaction, and applies FEFO (earliest expiry first); expired or insufficient stock is rejected on the server.
- A printable dispensing/medical form and receipt are available from each completed sale. The form is a record of information transcribed from the prescriber; it is not a new prescription.
- Staff have private, database-stored inbox/sent messages. Only the sender and intended recipient can access a message; sends and reads are audited.
- GRNs, sales, adjustments, controlled movements, and security events are timestamped and attributable to an account.
- The audit trail also records completed sales, message events, and opening receipt/dispensing forms. It is not a replacement for statutory retention or external financial audit requirements.
- Medicine, supplier, patient and staff master records can be edited by roles with the corresponding permission. Posted GRNs and sales are kept as transaction records rather than silently overwritten; correct stock discrepancies with a new adjustment and retain the audit history.
- MTN MoMo, Airtel Money, bank and card processing are not connected until the pharmacy has approved merchant/API access and provider-specific callback configuration. The payment method field is record-only; staff must verify an electronic payment with the provider before posting a completed sale. Never add API credentials to source files or share them in chat.
- SQLite is suitable for a single-pharmacy deployment with modest concurrent use. Use encrypted, tested backups and disk encryption on the server.
- Create a consistent SQLite backup with `.venv\Scripts\python.exe -m flask --app "app:create_app" backup`; encrypt backup copies, store them away from the server, and test recovery regularly.

## Operational boundary

This software manages workflow and records; it does not prescribe, validate clinical suitability, or replace a pharmacist's checks. It is not a legal determination that the controlled-medicine register meets local statutory format or retention rules. Before entering live patient information, the pharmacy's management must review Uganda privacy, pharmacy, medicines, controlled-drug, tax and retention requirements and obtain the appropriate professional/security review. Do not use the bundled local HTTP mode for live patient data.
