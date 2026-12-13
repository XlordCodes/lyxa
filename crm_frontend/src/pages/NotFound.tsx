import { Link } from 'react-router-dom'

/*
  An unknown URL used to render nothing: the shell disappeared and the page went
  white, which reads as a broken app rather than a wrong address.
*/
export default function NotFound() {
    return (
        <div className="flex min-h-[60vh] flex-col items-center justify-center px-6 text-center">
            <p className="text-micro font-medium uppercase tracking-[0.08em] text-ink-4">404</p>
            <h1 className="mt-2 text-[22px] font-semibold tracking-tight text-ink">This page does not exist</h1>
            <p className="mt-1.5 max-w-[420px] text-body text-ink-3">
                The address may be mistyped, or the page may have moved. Nothing was changed.
            </p>
            <Link
                to="/"
                className="mt-5 rounded-sm bg-ink px-3 py-1.5 text-[13px] font-medium text-panel transition-colors duration-1 ease-standard hover:bg-ink-2"
            >
                Back to the dashboard
            </Link>
        </div>
    )
}
