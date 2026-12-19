/**
 * The file a customer sent, in the thread.
 *
 * A photo is shown, a voice note is playable, and a document or a video is a
 * download with the name the customer's file had. What is not shown is a
 * spinner for ever or an empty frame: a file this workspace does not have says
 * so, in the sentence the API sent with it, and a file whose bytes will not draw
 * says so too, because a decode can fail on the client for reasons the server
 * cannot know - a truncated upload, a codec this browser does not have.
 *
 * Everything is named after the stored type, never after the message kind: the
 * kind is what WhatsApp said the file was, and the whole reason this component
 * asks the bytes is that the claim can be wrong. A picture stored as a picture
 * is "Download image"; a file whose bytes are HTML is "Download file".
 *
 * The bytes come through the API with the reader's token, so they are fetched as
 * a blob and handed to an object URL. An <img src> pointing at the route would
 * arrive without the Authorization header and fail as a broken image.
 */
import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import api from '../../lib/api'
import type { MessageMedia } from '../../types/chat'
import { errorMessage } from '@/lib/pagination';

function humanSize(bytes: number | null | undefined): string | null {
    if (typeof bytes !== 'number' || bytes <= 0) return null
    if (bytes < 1024) return `${bytes} B`
    if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

/** What to call a file, from what it actually is. */
function nounFor(mimeType: string, kind: string): string {
    if (mimeType.startsWith('image/')) return 'image'
    if (mimeType.startsWith('audio/')) return 'voice note'
    if (mimeType.startsWith('video/')) return 'video'
    if (mimeType === 'application/pdf') return 'document'
    if (!mimeType || mimeType === 'application/octet-stream') return 'file'
    return kind || 'file'
}

export function MessageMediaBlock({ media }: { media: MessageMedia }) {
    const queryClient = useQueryClient()
    const [retrying, setRetrying] = useState(false)
    const [objectUrl, setObjectUrl] = useState<string | null>(null)
    const [loadError, setLoadError] = useState<string | null>(null)
    // The browser was given bytes it could not draw. Distinct from loadError,
    // which is the fetch failing: this one is the file itself.
    const [broken, setBroken] = useState(false)
    const [saving, setSaving] = useState(false)
    // Whether this row's fetch has been asked for a second time from this
    // bubble. The pending sentence says "again" only when there was a first
    // time, which a person knows because they pressed the button.
    const [askedAgain, setAskedAgain] = useState(false)

    const shown = media.state === 'stored'
    const mime = (media.mime_type || '').toLowerCase()
    const inline =
        shown &&
        ((media.kind === 'image' && mime.startsWith('image/')) ||
            (media.kind === 'audio' && mime.startsWith('audio/')))

    useEffect(() => {
        if (!inline || broken) return
        let cancelled = false
        let created: string | null = null

        api.get(`/chat/media/${media.id}`, { responseType: 'blob' })
            .then((response) => {
                if (cancelled) return
                created = URL.createObjectURL(response.data as Blob)
                setObjectUrl(created)
            })
            .catch(() => {
                if (!cancelled) setLoadError('The file could not be loaded.')
            })

        return () => {
            cancelled = true
            if (created) URL.revokeObjectURL(created)
        }
    }, [media.id, inline, broken])

    const save = async () => {
        setSaving(true)
        setLoadError(null)
        try {
            const response = await api.get(`/chat/media/${media.id}`, {
                responseType: 'blob',
                timeout: 60000,
            })
            const disposition = (response.headers['content-disposition'] as string | undefined) ?? ''
            const name =
                /filename\*=UTF-8''([^;]+)/.exec(disposition)?.[1] ??
                /filename="?([^";]+)"?/.exec(disposition)?.[1] ??
                media.filename ??
                'file'
            const url = URL.createObjectURL(response.data as Blob)
            const anchor = document.createElement('a')
            anchor.href = url
            anchor.download = decodeURIComponent(name)
            document.body.appendChild(anchor)
            anchor.click()
            anchor.remove()
            URL.revokeObjectURL(url)
        } catch {
            setLoadError('The file could not be downloaded.')
        } finally {
            setSaving(false)
        }
    }

    const downloadRow = (note?: string | null) => (
        <div className="mt-1">
            {note ? (
                <p className="mb-1 max-w-[46ch] text-micro leading-4 opacity-90" data-media-note>
                    {note}
                </p>
            ) : null}
            <button
                type="button"
                onClick={save}
                disabled={saving}
                className="rounded-sm border border-current/40 px-2 py-1 text-micro font-medium hover:bg-white/10 disabled:opacity-60"
            >
                {saving ? 'Downloading…' : `Download ${media.filename || nounFor(mime, media.kind)}`}
                {humanSize(media.byte_size) ? ` (${humanSize(media.byte_size)})` : ''}
            </button>
            {loadError ? <p className="mt-1 text-micro opacity-90">{loadError}</p> : null}
        </div>
    )

    // A pending row is normally seconds. If it is still pending after this long,
    // something is not going to finish on its own - a queue nothing consumes
    // leaves it pending forever - so the bubble says it is still fetching and
    // offers the button again rather than showing a disabled button for a week.
    const PENDING_CAP_MS = 45_000
    const [capPassed, setCapPassed] = useState(false)
    useEffect(() => {
        if (media.state !== 'pending') {
            setCapPassed(false)
            // The row stopped being pending, so a later pending state is a new
            // fetch and not the continuation of the one that was asked again.
            setAskedAgain(false)
            return
        }
        const timer = setTimeout(() => setCapPassed(true), PENDING_CAP_MS)
        return () => clearTimeout(timer)
    }, [media.state])

    // The poll: one row's state, only while that row is pending.
    //
    // Not the message list - the question is "is this file here yet", and a
    // thread of two hundred messages is a lot of answer to a small question,
    // asked every few seconds by every open inbox. Three seconds is the
    // interval because a fetch that works takes one or two, so a person sees the
    // photo arrive without the thread asking more often than a person can read.
    // It stops on any terminal state, and the 45-second cap above stops it when
    // the row is never going to move.
    const pollState = media.state === 'pending' && !capPassed
    const { data: polledMedia } = useQuery({
        queryKey: ['media-state', media.id],
        queryFn: async () => {
            const response = await api.get<{ id: number; state: string; detail: string | null }>(
                `/chat/media/${media.id}/state`,
            )
            return response.data
        },
        enabled: pollState,
        refetchInterval: pollState ? 3000 : false,
        refetchIntervalInBackground: false,
        retry: false,
    })
    // The poll answers "is it here yet"; the thread is what turns the bubble
    // into the photo, so it is refetched once when the row reaches a terminal
    // state - and once only, because the row stops being pending.
    useEffect(() => {
        if (!polledMedia) return
        if (['stored', 'failed', 'too_large', 'deleted'].includes(polledMedia.state)) {
            queryClient.invalidateQueries({ queryKey: ['messages'] })
        }
    }, [polledMedia, queryClient])

    const tryAgain = async () => {
        setRetrying(true)
        setAskedAgain(true)
        setLoadError(null)
        try {
            await api.post(`/chat/media/${media.id}/retry`)
            // The thread is the source of truth for the row's state, so ask it
            // again rather than guessing here: the bubble turns into the photo
            // or the player when the fetch lands.
            await queryClient.invalidateQueries({ queryKey: ['messages'] })
        } catch (error) {
            // The route's own sentence: a queue that is down says so, and says
            // the file has not been asked for, rather than a generic failure.
            setLoadError(errorMessage(error))
        } finally {
            setRetrying(false)
        }
    }

    if (!shown) {
        // Not stored, and the reason is the API's sentence rather than a guess
        // made here: "too large to keep" and "could not be retrieved" lead to
        // different next steps.
        const failed = media.state === 'failed'
        // A fetch in flight has its own words. It used to fall through to the
        // no-sentence fallback, so at the one moment a person is watching, the
        // thread said the file was not available while it was being fetched -
        // the sentence for a row that has nothing to say, shown for the row that
        // had the most to say.
        const pending = media.state === 'pending'
        const sentence = pending
            ? capPassed
                ? 'Still fetching the file. It is taking longer than this normally does - you can ask again.'
                : askedAgain
                  ? 'Fetching the file again…'
                  : 'Fetching the file…'
            : media.detail || 'This file is not available in this workspace.'
        return (
            <div className="mt-1">
                <p className="max-w-[46ch] text-micro leading-4 opacity-90" data-media-state={media.state}>
                    {sentence}
                </p>
                {/* A failed fetch is not a lost file: the provider keeps a media
                    id fetchable for seven days, so this asks again. */}
                {failed || pending ? (
                    <button
                        type="button"
                        onClick={tryAgain}
                        disabled={retrying || (pending && !capPassed)}
                        className="mt-1 rounded-sm border border-current/40 px-2 py-1 text-micro font-medium hover:bg-white/10 disabled:opacity-60"
                        data-media-retry
                    >
                        {pending && !capPassed
                            ? 'Fetching…'
                            : retrying
                              ? 'Asking WhatsApp again…'
                              : 'Try again'}
                    </button>
                ) : null}
                {loadError ? <p className="mt-1 text-micro opacity-90">{loadError}</p> : null}
            </div>
        )
    }

    if (inline && media.kind === 'image' && !broken) {
        return (
            <div className="mt-1">
                {objectUrl ? (
                    <img
                        src={objectUrl}
                        alt="Photo the customer sent"
                        className="max-h-72 w-auto max-w-full rounded-sm border border-line/40"
                        data-inbound-image
                        onError={() => {
                            setBroken(true)
                            setObjectUrl(null)
                        }}
                    />
                ) : (
                    <p className="text-micro opacity-90">{loadError || 'Loading the photo…'}</p>
                )}
            </div>
        )
    }

    if (inline && media.kind === 'audio') {
        return (
            <div className="mt-1">
                {objectUrl ? (
                    <audio
                        controls
                        src={objectUrl}
                        className="max-w-full"
                        data-inbound-audio
                        onError={() => {
                            setBroken(true)
                            setObjectUrl(null)
                        }}
                    >
                        Your browser cannot play this voice note.
                    </audio>
                ) : (
                    <p className="text-micro opacity-90">
                        {broken ? 'This voice note could not be played. Download it to check what it is.' : loadError || 'Loading the voice note…'}
                    </p>
                )}
                {broken ? downloadRow(null) : null}
            </div>
        )
    }

    // A file the browser could not draw, or one that was never going to be drawn.
    const note = broken
        ? 'This file could not be shown. Download it to check what it is.'
        : media.detail
    return downloadRow(note)
}
