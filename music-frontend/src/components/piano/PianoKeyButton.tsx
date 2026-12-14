import React from "react";

export const PIANO_QWERTY_MAP: Record<string, string> = {
  KeyA: "C4",
  KeyW: "C#4",
  KeyS: "D4",
  KeyE: "D#4",
  KeyD: "E4",
  KeyF: "F4",
  KeyT: "F#4",
  KeyG: "G4",
  KeyY: "G#4",
  KeyH: "A4",
  KeyU: "A#4",
  KeyJ: "B4",
  KeyK: "C5",
  KeyO: "C#5",
  KeyL: "D5",
  KeyP: "D#5",
  Semicolon: "E5",
  Quote: "F5",
};

export function renderPianoNoteLabel(note: string, showEnharmonic = true) {
  if (note.includes("#")) {
    const letter = note[0];
    const octave = note[2];
    const sharp = `${letter}♯`;
    if (!showEnharmonic) {
      return (
        <span>
          {sharp}
          <sub>{octave}</sub>
        </span>
      );
    }
    const nextLetter = letter === "G" ? "A" : String.fromCharCode(letter.charCodeAt(0) + 1);
    const flat = `${nextLetter}♭`;
    return (
      <>
        <span>
          {sharp}
          <sub>{octave}</sub>
        </span>
        <br />
        <span>
          {flat}
          <sub>{octave}</sub>
        </span>
      </>
    );
  }
  return (
    <>
      {note[0]}
      <sub>{note[1]}</sub>
    </>
  );
}

export interface PianoKeyButtonProps {
  note: string;
  pressed: boolean;
  hand?: "L" | "R";
  targetHand?: "L" | "R";
  velocity: number;
  onPlay: (note: string) => void;
  onStop: (note: string) => void;
  showEnharmonic?: boolean;
  tabIndex?: number;
  ariaLabelPrefix?: string;
}

export const PianoKeyButton = React.memo(function PianoKeyButton({
  note,
  pressed,
  hand,
  targetHand,
  velocity,
  onPlay,
  onStop,
  showEnharmonic = true,
  tabIndex,
  ariaLabelPrefix = "Nốt",
}: PianoKeyButtonProps) {
  const velocityLevel = Math.max(0, Math.min(1, velocity));

  return (
    <button
      type="button"
      data-note={note}
      data-hand={pressed && hand ? hand : undefined}
      data-target={!pressed && targetHand ? targetHand : undefined}
      className={pressed ? "pressed" : ""}
      style={{ "--velocity-stop": `${velocityLevel * 100}%` } as React.CSSProperties}
      onPointerDown={event => {
        if (event.pointerType === "touch") return;
        event.preventDefault();
        if (event.button === 0) onPlay(note);
      }}
      onPointerEnter={event => {
        if (event.pointerType !== "touch" && event.buttons === 1) onPlay(note);
      }}
      onPointerLeave={event => {
        if (event.pointerType !== "touch" && event.buttons === 1) onStop(note);
      }}
      onPointerUp={event => {
        if (event.pointerType !== "touch" && event.button === 0) onStop(note);
      }}
      onPointerCancel={event => {
        if (event.pointerType !== "touch") onStop(note);
      }}
      aria-label={`${ariaLabelPrefix} ${note}`}
      tabIndex={tabIndex}
    >
      <span>{renderPianoNoteLabel(note, showEnharmonic)}</span>
    </button>
  );
});

export default PianoKeyButton;

