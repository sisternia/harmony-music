import { useCallback, useEffect, useRef, useState } from 'react';
import { midiNoteName } from '../utils/transcription';

export type WebMidiStatus = 'idle' | 'ready' | 'unsupported' | 'denied';

export function useWebMidi({
  onNoteOn,
  onNoteOff,
}: {
  onNoteOn: (note: string, velocity: number) => void;
  onNoteOff: (note: string) => void;
}) {
  const [status, setStatus] = useState<WebMidiStatus>('idle');
  const [devices, setDevices] = useState<string[]>([]);
  const [lastNote, setLastNote] = useState<string | null>(null);
  const accessRef = useRef<MIDIAccess | null>(null);
  const handlersRef = useRef({ onNoteOn, onNoteOff });

  useEffect(() => {
    handlersRef.current = { onNoteOn, onNoteOff };
  }, [onNoteOn, onNoteOff]);

  const bindInputs = useCallback((access: MIDIAccess) => {
    const names: string[] = [];
    access.inputs.forEach(input => {
      if (input.state === 'connected' || !input.state) {
        names.push((input.name || 'MIDI Keyboard').trim());
      }
      input.onmidimessage = event => {
        const data = event.data;
        if (!data || data.length < 2) return;
        const cmd = data[0] & 0xf0;
        const pitch = data[1];
        const vel = data.length > 2 ? data[2] : 0;
        if (pitch < 21 || pitch > 108) return;
        const name = midiNoteName(pitch);
        if (cmd === 0x90 && vel > 0) {
          setLastNote(name);
          handlersRef.current.onNoteOn(name, Math.max(0.1, vel / 127));
        } else if (cmd === 0x80 || (cmd === 0x90 && vel === 0)) {
          handlersRef.current.onNoteOff(name);
        }
      };
    });
    setDevices(names);
  }, []);

  const connect = useCallback(async () => {
    if (typeof navigator === 'undefined' || typeof navigator.requestMIDIAccess !== 'function') {
      setStatus('unsupported');
      return;
    }
    try {
      const access = await navigator.requestMIDIAccess({ sysex: false });
      accessRef.current = access;
      setStatus('ready');
      bindInputs(access);
      access.onstatechange = () => bindInputs(access);
    } catch {
      setStatus('denied');
    }
  }, [bindInputs]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void connect();
    }, 0);
    return () => {
      window.clearTimeout(timer);
      const access = accessRef.current;
      if (access) {
        access.onstatechange = null;
        access.inputs.forEach(input => {
          input.onmidimessage = null;
        });
      }
    };
  }, [connect]);

  return {
    status,
    devices,
    connected: devices.length > 0,
    lastNote,
    reconnect: connect,
  };
}
