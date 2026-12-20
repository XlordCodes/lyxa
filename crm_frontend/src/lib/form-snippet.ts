import { API_BASE } from '@/lib/api'

/**
 * The snippet a shop pastes into its own page.
 *
 * A plain form with no script, because the page belongs to the shop and may have
 * its own ideas about JavaScript. The route reads a form post as well as JSON for
 * exactly this reason. The hidden field is the honeypot: hidden from the eye and
 * from a screen reader, and anything that fills it is not a person.
 */
export function formSnippet(token: string) {
    return `<form action="${API_BASE}/capture/${token}" method="post" id="northstar-form">
  <p>
    <label for="ns-name">Your name</label><br />
    <input id="ns-name" name="name" required maxlength="200" />
  </p>
  <p>
    <label for="ns-phone">Phone</label><br />
    <input id="ns-phone" name="phone" maxlength="32" />
  </p>
  <p>
    <label for="ns-email">Email</label><br />
    <input id="ns-email" name="email" type="email" maxlength="255" />
  </p>
  <p>
    <label for="ns-message">What do you need?</label><br />
    <textarea id="ns-message" name="message" rows="4" maxlength="2000"></textarea>
  </p>
  <!-- Not for people. Anything that fills this is a machine. -->
  <div style="position:absolute;left:-9999px" aria-hidden="true">
    <label for="ns-website">Website</label>
    <input id="ns-website" name="website" tabindex="-1" autocomplete="off" />
  </div>
  <button type="submit">Send</button>
</form>`
}
