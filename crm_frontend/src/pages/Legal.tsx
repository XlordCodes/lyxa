import { Link } from 'react-router-dom'
import { LEGAL_DOCUMENTS } from '@/content/legal'
import { useLegalDocuments } from '@/hooks/useLegalDocuments'

/*
  The terms and the privacy notice, as pages a signup can link to.

  The text comes from content/legal.ts, which is where the legal pack gets
  pasted. The version comes from the API, so what this page shows and what a
  signup records cannot drift apart.
*/
export default function Legal({ document }: { document: 'terms' | 'privacy' }) {
    const { data: documents = [] } = useLegalDocuments()
    const current = documents.find((row) => row.document === document)
    const content = LEGAL_DOCUMENTS[document]

    return (
        <div className="mx-auto max-w-2xl px-6 py-12">
            <h1 className="text-xl font-semibold text-ink">{content.title}</h1>
            <p className="mt-1 text-micro text-ink-3">
                {current
                    ? current.published
                        ? `Version ${current.version}`
                        : 'Not published yet: this deployment has not been given the approved text'
                    : 'Version unavailable'}
            </p>
            <div className="mt-6 whitespace-pre-wrap text-body leading-6 text-ink-2">{content.body}</div>
            <p className="mt-8 text-micro text-ink-3">
                <Link to="/register" className="underline">Back to sign up</Link>
                {' · '}
                <Link to="/login" className="underline">Sign in</Link>
            </p>
        </div>
    )
}
