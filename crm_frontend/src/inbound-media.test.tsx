/**
 * The file a customer sent, as the thread shows it.
 *
 * What this guards: a photo has to be visible, a voice note has to be playable,
 * and a file this workspace does not have has to say so in the API's own words.
 * The failure this replaces is the quiet one - a message that arrives with a file
 * and renders as a message with no file, which reads as "nothing was sent".
 */
import { describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

import api from '@/lib/api';
import { MessageMediaBlock } from '@/components/inbox/MessageMedia';

const stored = {
  id: 12,
  kind: 'image' as const,
  mime_type: 'image/jpeg',
  byte_size: 2048,
  filename: null,
  state: 'stored',
  detail: null,
};

function renderWithClient(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe('the file a customer sent', () => {
  it('shows a photo inline', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({ data: new Blob(['x'], { type: 'image/jpeg' }) } as never);

    renderWithClient(<MessageMediaBlock media={stored} />);

    await waitFor(() => {
      expect(screen.getByAltText(/photo the customer sent/i)).toBeTruthy();
    });
    expect(api.get).toHaveBeenCalledWith('/chat/media/12', { responseType: 'blob' });
  });

  it('plays a voice note', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({ data: new Blob(['x'], { type: 'audio/ogg' }) } as never);

    const { container } = renderWithClient(
      <MessageMediaBlock media={{ ...stored, kind: 'audio', mime_type: 'audio/ogg' }} />,
    );

    await waitFor(() => {
      const audio = container.querySelector('audio[data-inbound-audio]');
      expect(audio).toBeTruthy();
      expect(audio?.hasAttribute('controls')).toBe(true);
    });
  });

  it('says a file could not be retrieved, in the sentence the API sent', () => {
    renderWithClient(
      <MessageMediaBlock
        media={{
          ...stored,
          state: 'failed',
          detail: 'The file could not be retrieved from WhatsApp.',
        }}
      />,
    );

    expect(screen.getByText(/could not be retrieved from WhatsApp/i)).toBeTruthy();
    // And no broken image: a failed file is not rendered as an empty frame.
    expect(screen.queryByAltText(/photo the customer sent/i)).toBeNull();
  });

  it('says so when the browser cannot draw a file it was given', async () => {
    // The bytes passed the sniff and still would not decode - a truncated
    // upload, a codec this browser does not have. A broken frame with alt text
    // and nothing else reads as "the product is broken", not "this file is".
    vi.spyOn(api, 'get').mockResolvedValue({ data: new Blob(['x'], { type: 'image/png' }) } as never);

    const { container } = renderWithClient(<MessageMediaBlock media={stored} />);

    await waitFor(() => expect(container.querySelector('img[data-inbound-image]')).toBeTruthy());
    const image = container.querySelector('img[data-inbound-image]') as HTMLImageElement;
    image.dispatchEvent(new Event('error'));

    await waitFor(() => {
      expect(screen.getByText(/could not be shown\. Download it to check what it is/i)).toBeTruthy();
    });
    expect(screen.getByRole('button', { name: /download image/i })).toBeTruthy();
    expect(container.querySelector('img[data-inbound-image]')).toBeNull();
  });

  it('offers Try again on a failed file, and asks the route', async () => {
    // A failed fetch is not a lost file: the provider keeps a media id for seven
    // days, so the bubble has to offer the way back.
    vi.spyOn(api, 'post').mockResolvedValue({ data: { state: 'pending' } } as never);

    renderWithClient(
      <MessageMediaBlock
        media={{ ...stored, state: 'failed', detail: 'The file could not be retrieved from WhatsApp.' }}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /try again/i }));

    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/chat/media/12/retry'));
  });

  it('says a fetch is in flight rather than that the file is not here', () => {
    // The class: a state shown with the sentence for a different state. Pending
    // fell through to the no-sentence fallback, so the thread said "This file is
    // not available in this workspace." at the exact moment it was being
    // fetched, and the button vanished, which reads as a bubble that gave up.
    renderWithClient(<MessageMediaBlock media={{ ...stored, state: 'pending', detail: null }} />);

    expect(screen.getByText(/fetching the file…/i)).toBeTruthy();
    expect(screen.queryByText(/not available in this workspace/i)).toBeNull();
    const button = screen.getByRole('button', { name: /fetching/i }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
  });

  it('does not call a first fetch a repeat', async () => {
    // The class: copy that claims a repeat that did not happen. A customer's
    // photo arriving for the first time said "Fetching the file again…", which
    // tells the person watching that we already asked once and are asking a
    // second time - a claim about our own behaviour that was not true. "Again"
    // belongs on the fetch the reader asked for.
    vi.spyOn(api, 'post').mockResolvedValue({ data: { state: 'pending' } } as never);
    vi.spyOn(api, 'get').mockResolvedValue({ data: { id: 12, state: 'pending', detail: null } } as never);

    renderWithClient(<MessageMediaBlock media={{ ...stored, state: 'pending', detail: null }} />);

    const first = screen.getByText(/fetching the file/i);
    expect(first.textContent || '').not.toMatch(/again/i);
  });

  it('says again only after the reader asked again', async () => {
    // The other half of the same class: the sentence has to change when the
    // repeat is real, or the fix would be a different untrue claim. The thread
    // is what turns the row back to pending, so the rerender here is the thread
    // answering the retry.
    vi.spyOn(api, 'post').mockResolvedValue({ data: { state: 'pending' } } as never);
    vi.spyOn(api, 'get').mockResolvedValue({ data: { id: 12, state: 'pending', detail: null } } as never);

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const failed = {
      ...stored,
      state: 'failed' as const,
      detail: 'The file could not be retrieved from WhatsApp.',
    };
    const { rerender } = render(
      <QueryClientProvider client={client}>
        <MessageMediaBlock media={failed} />
      </QueryClientProvider>,
    );

    fireEvent.click(screen.getByRole('button', { name: /try again/i }));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/chat/media/12/retry'));

    rerender(
      <QueryClientProvider client={client}>
        <MessageMediaBlock media={{ ...stored, state: 'pending', detail: null }} />
      </QueryClientProvider>,
    );

    expect(screen.getByText(/fetching the file again/i)).toBeTruthy();
  });

  it('asks one row for its state while it is pending, not the whole thread', async () => {
    // The poll exists so a person sees the photo arrive without a reload. It asks
    // the state route - one row, a small answer - rather than the message list,
    // which is every message in the thread and is what every open inbox would be
    // asking for every few seconds.
    const get = vi.spyOn(api, 'get').mockResolvedValue({
      data: { id: 12, state: 'pending', detail: null },
    } as never);

    renderWithClient(<MessageMediaBlock media={{ ...stored, state: 'pending', detail: null }} />);

    await waitFor(() => {
      expect(get).toHaveBeenCalledWith('/chat/media/12/state');
    });
    expect(get).not.toHaveBeenCalledWith(expect.stringContaining('/messages'));
  });

  it('stops saying it is fetching once the wait stops being normal', async () => {
    // A queue nothing consumes leaves the row pending forever. The cap is in the
    // code rather than in somebody's head: past it the bubble says it is still
    // fetching AND the button works again.
    vi.useFakeTimers();
    try {
      renderWithClient(<MessageMediaBlock media={{ ...stored, state: 'pending', detail: null }} />);

      expect(screen.getByRole('button', { name: /fetching/i })).toBeTruthy();

      act(() => {
        vi.advanceTimersByTime(46_000);
      });

      expect(screen.getByText(/still fetching the file/i)).toBeTruthy();
      const button = screen.getByRole('button', { name: /try again/i }) as HTMLButtonElement;
      expect(button.disabled).toBe(false);
    } finally {
      vi.useRealTimers();
    }
  });

  it('says what the route said when the queue is down, not a generic failure', async () => {
    const sentence =
      'The file could not be asked for again just now, so nothing is being fetched. Try again in a moment.';
    vi.spyOn(api, 'post').mockRejectedValue({
      isAxiosError: true,
      message: 'Request failed with status code 503',
      response: { status: 503, data: { error: { message: sentence } } },
    });

    renderWithClient(
      <MessageMediaBlock
        media={{ ...stored, state: 'failed', detail: 'The file could not be retrieved from WhatsApp.' }}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /try again/i }));

    await waitFor(() => expect(screen.getByText(sentence)).toBeTruthy());
    expect(screen.queryByText(/Request failed with status code/)).toBeNull();
  });

  it('names the download after the stored type, not the message kind', () => {
    // WhatsApp said audio; the bytes are a PNG. The label follows the bytes,
    // because the claim is the thing that was wrong.
    renderWithClient(
      <MessageMediaBlock
        media={{ ...stored, kind: 'audio', mime_type: 'image/png', byte_size: 1024 }}
      />,
    );

    expect(screen.getByRole('button', { name: /download image \(1 KB\)/i })).toBeTruthy();
  });

  it('does not draw an image for a file whose bytes are not one', async () => {
    // A file that claimed to be a picture and is not: the API stored what the
    // bytes are and said so. An <img> here is an empty frame with no reason.
    vi.spyOn(api, 'get').mockResolvedValue({ data: new Blob(['x']) } as never);

    renderWithClient(
      <MessageMediaBlock
        media={{
          ...stored,
          kind: 'image',
          mime_type: 'application/octet-stream',
          detail: 'This file is not a type this product can show, so it is kept as a download.',
        }}
      />,
    );

    expect(screen.queryByAltText(/photo the customer sent/i)).toBeNull();
    expect(screen.getByText(/not a type this product can show/i)).toBeTruthy();
    expect(screen.getByRole('button', { name: /download/i })).toBeTruthy();
  });

  it('offers a document as a download named the way the customer named it', () => {
    renderWithClient(
      <MessageMediaBlock
        media={{
          ...stored,
          kind: 'document',
          mime_type: 'application/pdf',
          filename: 'purchase-order.pdf',
          byte_size: 3 * 1024 * 1024,
        }}
      />,
    );

    const button = screen.getByRole('button', { name: /download purchase-order\.pdf/i });
    expect(button.textContent).toContain('3.0 MB');
  });
});
