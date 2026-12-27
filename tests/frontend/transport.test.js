import { describe, expect, it, vi } from 'vitest';
import fs from 'node:fs';
import vm from 'node:vm';

function load(name, overrides = {}) {
  const source = fs.readFileSync(new URL('../../src/laptop_remote/static/js/' + name + '.js', import.meta.url), 'utf8');
  const storage = new Map([['session_token', 'token']]);
  const context = vm.createContext({
    document: { getElementById: vi.fn(() => null), querySelector: vi.fn(() => null), addEventListener: vi.fn() },
    localStorage: { getItem: k => storage.get(k), removeItem: k => storage.delete(k) },
    setTimeout, clearTimeout, AbortController,
    showToast: vi.fn(), showPinOverlay: vi.fn(), vibrate: vi.fn(),
    fetch: vi.fn(), updateAudioUI: vi.fn(),
    ...overrides
  });
  vm.runInContext(source, context);
  return { context, storage };
}

describe('transport safety', () => {
  it('forgets only after confirmed server success', async () => {
    const { context, storage } = load('transport');
    context.fetch.mockResolvedValue({ ok: true, json: async () => ({ ok: false }) });
    await context.forgetDevice();
    expect(storage.get('session_token')).toBe('token');
    context.fetch.mockResolvedValue({ ok: true, json: async () => ({ ok: true }) });
    await context.forgetDevice();
    expect(storage.has('session_token')).toBe(false);
  });

  it('uses server acknowledgement and never replays timed out commands', async () => {
    const ack = vi.fn().mockResolvedValueOnce({ ok: false }).mockRejectedValueOnce(new Error('timeout'));
    const { context } = load('transport', { mockSocket: { connected: true, timeout: () => ({ emitWithAck: ack }) } });
    vm.runInContext('socket = mockSocket', context);
    expect(await context.socketSend('key', { action: 'next_slide' })).toBe(false);
    expect(await context.socketSend('key', { action: 'next_slide' })).toBe(false);
    expect(context.fetch).not.toHaveBeenCalled();
  });

  it('falls back to HTTP volume controls and consumes the audio response', async () => {
    const { context } = load('transport');
    context.fetch.mockResolvedValue({ ok: true, json: async () => ({ ok: true, volume: 0, muted: false }) });
    expect(await context.socketSend('volume_toggle_mute')).toBe(true);
    expect(context.fetch.mock.calls[0][0]).toBe('/volume');
    expect(JSON.parse(context.fetch.mock.calls[0][1].body)).toEqual({ action: 'toggle_mute' });
    expect(context.updateAudioUI).toHaveBeenCalledWith({ ok: true, volume: 0, muted: false });
  });
});

describe('presentation counter', () => {
  it('changes the local estimate only after successful navigation', async () => {
    const counter = { textContent: '1' };
    const send = vi.fn().mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    const { context } = load('presentation', { send, document: {
      addEventListener: vi.fn(), getElementById: () => counter
    } });
    await context.slideCtrl('next_slide');
    expect(counter.textContent).toBe('1');
    await context.slideCtrl('next_slide');
    expect(counter.textContent).toBe('2');
  });
});
