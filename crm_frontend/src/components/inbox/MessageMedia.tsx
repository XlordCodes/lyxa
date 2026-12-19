/**
 * The file a customer sent, in the thread.
 *
 * A photo is shown, a voice note is playable, and a document or a video is a
 * download with the name the customer's file had. What is not shown is a
 * spinner for ever: a file this workspace does not have says so, in the sentence
 * the API sent with it, because "the customer sent a photo and it is not here"
 * is a fact somebody has to be able to see and act on.
 *
 * The bytes come through the API with the reader's token, so they are fetched as
 * a blob and handed to an object URL. An <img src> pointing at the route would
 * arrive without the Authorization header and fail as a broken image.
 */
import { useEffect, useState } from 'react'

import api from '../../lib/api'
import type { MessageMedia } from '../../types/chat'

function humanSize(bytes: number | null | undefined): string | null {
    if (typeof bytes !== 'number' || bytes <= 0) return null
    if (bytes < 1024) return `${bytes} B`
    if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export function MessageMediaBlock({ media }: { media: MessageMedia }) {
    const [objectUrl, setObjectUrl] = useState<string | null>(null)
    const [loadError, setLoadError] = useState<string | null>(null)
    const [saving, setSaving] = useState(false)

    const shown = media.state === 'stored'
    // Inline only when the stored type really is a picture or a sound. A file
    // whose bytes are not what WhatsApp said is stored as what it is, and an
    // <img> pointed at it is an empty frame with no explanation.
    const mime = (media.mime_type || '').toLowerCase()
    const inline =
        (media.kind === 'image' && mime.startsWith('image/')) ||
        (media.kind === 'audio' && mime.startsWith('audio/'))

    useEffect(() => {
        if (!shown || !inline) return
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
    }, [media.id, media.kind, shown, inline])

    if (!shown) {
        // Not stored, and the reason is the API's sentence rather than a guess
        // made here: "too large to keep" and "could not be retrieved" lead to
        // different next steps.
        return (
            <p className="mt-1 max-w-[46ch] text-micro leading-4 opacity-90" data-media-state={media.state}>
                {media.detail || 'This file is not available in this workspace.'}
            </p>
        )
    }

    if (inline && media.kind === 'image') {
        return (
            <div className="mt-1">
                {objectUrl ? (
                    <img
                        src={objectUrl}
                        alt="Photo the customer sent"
                        className="max-h-72 w-auto max-w-full rounded-sm border border-line/40"
                        data-inbound-image
                    />
                ) : (
                    <p className="text-micro opacity-90">
                        {loadError || 'Loading the photo…'}
                    </p>
                )}
            </div>
        )
    }

    if (inline && media.kind === 'audio') {
        return (
            <div className="mt-1">
                {objectUrl ? (
                    <audio controls src={objectUrl} className="max-w-full" data-inbound-audio>
                        Your browser cannot play this voice note.
                    </audio>
                ) : (
                    <p className="text-micro opacity-90">
                        {loadError || 'Loading the voice note…'}
                    </p>
                )}
            </div>
        )
    }

    const save = async () => {
        setSaving(true)
        setLoadError(null)
        try {
            const response = await api.get(`/chat/media/${media.id}`, {
                responseType: 'blob',
                timeout: 60000,
            })
            const disposition = String(response.headers['content-disposition'] ?? '')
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

    return (
        <div className="mt-1">
            {media.detail ? (
                <p className="mb-1 max-w-[46ch] text-micro leading-4 opacity-90" data-media-note>
                    {media.detail}
                </p>
            ) : null}
            <button
                type="button"
                onClick={save}
                disabled={saving}
                className="rounded-sm border border-current/40 px-2 py-1 text-micro font-medium hover:bg-white/10 disabled:opacity-60"
            >
                {saving ? 'Downloading…' : `Download ${media.filename || media.kind}`}
                {humanSize(media.byte_size) ? ` (${humanSize(media.byte_size)})` : ''}
            </button>
            {loadError ? <p className="mt-1 text-micro opacity-90">{loadError}</p> : null}
        </div>
    )
}
