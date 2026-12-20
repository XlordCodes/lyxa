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
    return `<form action="${API_BASE}/capture/${token}" method="post" id="lyxa-form">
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
  <!-- Filled by the script below when a person submits from a browser that
       already looked around the site, so the visit becomes theirs. -->
  <input type="hidden" id="lyxa-visitor" name="visitor_id" value="" />
  <!-- Not for people. Anything that fills this is a machine. -->
  <div style="position:absolute;left:-9999px" aria-hidden="true">
    <label for="ns-website">Website</label>
    <input id="ns-website" name="website" tabindex="-1" autocomplete="off" />
  </div>
  <button type="submit">Send</button>
</form>`
}

/**
 * The other half of the same paste: what the page records about a visit.
 *
 * One script, and it does two things. It keeps a random id in this browser's
 * storage and posts a page view to the workspace, so a shop can answer "who has
 * been looking at the price page". It also fills the hidden visitor field in the
 * form above, which is how a visit becomes a person: when the same browser
 * writes in, the views it already made attach to whoever filled the form in.
 *
 * Nothing here is a fingerprint. The id is random, it belongs to the browser
 * rather than the person, and clearing site data ends it. A visit nobody has
 * identified is stored and never guessed into somebody.
 */
export function pageViewSnippet(token: string) {
    return `<script>
  (function () {
    try {
      var key = 'lyxa_visitor';
      var id = localStorage.getItem(key);
      if (!id) {
        id = (window.crypto && window.crypto.randomUUID)
          ? window.crypto.randomUUID()
          : String(Date.now()) + Math.random().toString(16).slice(2);
        localStorage.setItem(key, id);
      }
      var field = document.getElementById('lyxa-visitor');
      if (field) { field.value = id; }
      fetch('${API_BASE}/capture/view/${token}', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ visitor_id: id, path: location.pathname }),
        keepalive: true,
      }).catch(function () {});
    } catch (e) {}
  })();
</script>`
}
