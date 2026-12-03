# 004: Invoice lifecycle gotchas (restored from deleted comments)

## Decision
- Deleting an invoice cascades to its reminders, and must not block deleting the client afterwards.
- Reminders for an invoice are returned only after checking the invoice belongs to the signed-in user.
- An invoice must go through **sent** before it can be **paid**.
- The overdue scheduler only processes invoices in **sent** status; tests mark an invoice as sent by hand so the scheduler picks it up.
- Phone numbers are stored with every non-digit character removed.
- Registering with an email that already exists returns 400.
- Sending a reminder takes an empty JSON body: the channel is optional and has a default.
