# Controls whose effect does not match their label

The inventory resolves every control to the endpoint its handler reaches, and
the gate fails on one that reaches none without a written reason. That is the
mechanical half. This is the half a machine cannot do: of the controls that
reach no endpoint, which ones have a label that promises work?

A control that opens a dialog, fills the composer or removes a row from an
unsaved draft is a **step** - the flow ends at an endpoint further along, and
the person is not misled. A control labelled Delete that only closes something
is a **lie**. This list is every control whose label promises work and that
reaches no endpoint, with which one it is.

## What the list found

Reading these turned up a bug in the reader rather than in the product:
`endpointsIn` looked up a called function by `callee.name`, which is undefined on
an Identifier (its name is in `.text`). So every handler that called a local
helper was filed as "changes only what is on the screen" - a Save that PATCHes
`/tasks/{id}`, a Copy pay link that mints one through `POST /invoices/{id}/pay-link`.
Twenty-eight controls were in that bucket. With the lookup fixed, 116 controls
reach an endpoint rather than 88, and this list is what is genuinely left.

That the error ran in the safe direction - it over-reported controls as local
rather than under-reporting - is luck, not design. The planted control in the
gate's test now covers the other direction.

## The list

Each row's reason is written in `docs/action-inventory-allow.json`, naming the
endpoint that finishes the flow, and `test_every_audited_label_has_its_reason_written_down`
fails when a row here has none. `test_every_route_a_reason_cites_is_a_route_this_app_serves`
fails when a reason names a route the app does not serve.

Every one is a step. None of them misleads, and each says what it is a step in.

| Control | What it actually does | Step or lie |
| --- | --- | --- |
| ContactDrawer - Erase messages | Opens the erase dialog. The dialog's confirm calls the erasure route. | step |
| ContactDrawer - Delete customer | Opens the delete dialog. The dialog's confirm calls the delete route. | step |
| ListView - Convert | Opens the convert-lead dialog with the row's lead. The dialog submits. | step |
| ListView - Delete (bulk bar) | Opens the bulk-delete confirmation. | step |
| Leads - Convert | Opens the convert dialog for that lead. | step |
| IngestKeys - Revoke | Opens the revoke confirmation, naming the key. | step |
| Settings - Remove (team) | Opens the confirmation for removing that member. | step |
| Finance - Cancel pay link | Opens the revoke dialog. Confirming cancels the link and offers the replacement. | step |
| Finance - Record payment | Opens the payment dialog with the balance filled in. | step |
| Finance - Void invoice | Opens the void dialog, asking for a reason. | step |
| Finance - Send via Email | Opens the email dialog with the invoice attached at send time. The dialog's send button calls the invoice's own send route. | step |
| Finance - Send on WhatsApp | Opens the send dialog, and refuses in words when the invoice has no document attached. | step |
| Campaigns - Remove rule | Removes the rule from the segment draft on screen. It is persisted when the campaign is saved. | step |
| InboxPage - Send again | Puts the unconfirmed message's text back in the composer. The composer's send is the control that posts. | step |
| InboxPage - Insert a saved reply | Fills the composer from the chosen reply. | step |
| InboxPage - Name this saved reply | The text field for the name; the save is the button beside it. | step |
| InboxPage - Save as reply | Opens the naming prompt for the composer's text. | step |
| TwoFactorCard - I have saved them | Closes the recovery-codes panel. The codes were stored when the second factor was switched on. | step |

The twenty-four `Cancel` controls are dialog closes: every one of them shuts a
form that has not been submitted, and none of them cancels work already sent.
That is what the word means in this product, and it is what they do.

## What this list does not cover

A control whose label promises work and whose handler *does* reach an endpoint
whose effect differs from the label - "Delete" that archives, "Send" that only
queues - is not in here, because the inventory answers "does it reach an
endpoint", not "does that endpoint do what the word says". That question is
per-route and is answered where the route is written, by the audit rows and the
tests beside it.
