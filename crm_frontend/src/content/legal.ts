/*
  The text of the terms and the privacy notice.

  THIS FILE IS A PLACEHOLDER. The real text is the operator's legal pack, and
  nobody in this repository is qualified to write it. Before launch, replace the
  two `body` strings below with the approved text and set
  LEGAL_TERMS_VERSION and LEGAL_PRIVACY_VERSION in the backend environment to
  the version identifiers that text carries.

  Everything else is wired: the signup screen links to these pages, records which
  version was accepted, and refuses a signup that carries a different one. Until
  the text is pasted in, a signup records `unpublished` and the pages say so.
*/

export interface LegalDocument {
    document: 'terms' | 'privacy'
    title: string
    body: string
}

export const LEGAL_DOCUMENTS: Record<'terms' | 'privacy', LegalDocument> = {
    terms: {
        document: 'terms',
        title: 'Terms of service',
        body: `The terms of service have not been pasted in yet.

Replace this paragraph with the approved terms of service. The version string
that goes with it belongs in LEGAL_TERMS_VERSION in the backend environment, and
the two must match or signup will refuse.`,
    },
    privacy: {
        document: 'privacy',
        title: 'Privacy notice',
        body: `The privacy notice has not been pasted in yet.

Replace this paragraph with the approved privacy notice. The version string that
goes with it belongs in LEGAL_PRIVACY_VERSION in the backend environment, and the
two must match or signup will refuse.`,
    },
}
