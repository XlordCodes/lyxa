# Action inventory

`node scripts/action_inventory.mjs` walks the frontend with the TypeScript
compiler API and writes `scripts/actions.json`: every element a person can act
on, the endpoint its handler reaches, and a verdict.

The class it guards: an action a user can take that has no backend behind it, or
whose backend does not do what the label says. Logout was the example - the menu
item existed, cleared the session on screen, and called nothing, so a copied
token stayed valid for its full thirty minutes. Sign-in, sign-up and the
WhatsApp webhook were the same shape from the other side: the code existed and
did not work in the posture the product deploys in.

How it resolves an endpoint: the handler's own api calls, then any identifier it
names (a mutation object, a submit function, a hook result), then the hooks those
come from by following the import rather than guessing from a file name. A button
with no handler inside a form takes the form's `onSubmit`.

Verdicts:

- `has endpoint` - the handler reaches an API route.
- `NO ENDPOINT` - the label promises the server something (save, delete, send,
  invite, log out) and the handler reaches nothing. These need a person to look;
  some open a dialog and are fine, and at least one was a real defect.
- `local` - no endpoint and no promise of one: opens a sheet, selects a row,
  cancels.

A button inside a sheet, dialog or menu trigger opens it: that is a local action
however much its label promises, because the form inside is what does the work.
A handler that only calls setState is the same.

Current output: 190 actions - 48 with a resolved endpoint, 57 that open a
dialog, 77 local, and 8 flagged. Of those 8, two are the confirmed defect the
inventory was built for: "Log out" in the sidebar and "Sign out" in the
session-expired dialog reached nothing. The other six need a person.

Not finished: the status column that matters most - does a CI test exercise this
route - is not wired yet, and a label built from state still reads as its
surrounding text.
