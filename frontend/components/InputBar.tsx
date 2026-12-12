"use client";

import { FormEvent, useEffect, useRef, useState } from "react";

interface InputBarProps {
  placeholder: string;
  liveCaption?: string;
  submitLabel?: string;
  clearOnSubmit?: boolean;
  disabled?: boolean;
  secondaryActionLabel?: string;
  secondaryActionTitle?: string;
  secondaryActionClassName?: string;
  secondaryActionDisabled?: boolean;
  onSecondaryAction?: () => Promise<void> | void;
  onSecondaryActionPressStart?: () => Promise<void> | void;
  onSecondaryActionPressEnd?: () => Promise<void> | void;
  onSecondaryActionPressCancel?: () => Promise<void> | void;
  onSubmit: (text: string) => Promise<void> | void;
}

export function InputBar({
  placeholder,
  liveCaption,
  submitLabel = "Send",
  clearOnSubmit = false,
  disabled,
  secondaryActionLabel,
  secondaryActionTitle,
  secondaryActionClassName,
  secondaryActionDisabled,
  onSecondaryAction,
  onSecondaryActionPressStart,
  onSecondaryActionPressEnd,
  onSecondaryActionPressCancel,
  onSubmit,
}: InputBarProps) {
  const [value, setValue] = useState("");
  const activePress = useRef<number | "keyboard" | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const input = inputRef.current;
    if (input && liveCaption !== undefined) input.scrollLeft = input.scrollWidth;
  }, [liveCaption]);

  const finishPress = (press: number | "keyboard", cancelled = false) => {
    if (activePress.current !== press) return;
    activePress.current = null;
    const finish = cancelled ? onSecondaryActionPressCancel ?? onSecondaryActionPressEnd : onSecondaryActionPressEnd;
    void finish?.();
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = value.trim();
    if (!trimmed || disabled || liveCaption !== undefined) {
      return;
    }
    if (clearOnSubmit) setValue("");
    await onSubmit(trimmed);
    if (!clearOnSubmit) setValue("");
  };

  return (
    <form className="input-row" onSubmit={handleSubmit}>
      <input
        ref={inputRef}
        value={liveCaption ?? value}
        onChange={(event) => setValue(event.target.value)}
        placeholder={liveCaption === undefined ? placeholder : "Live captions…"}
        aria-label={liveCaption === undefined ? undefined : "Live captions"}
        readOnly={liveCaption !== undefined}
        disabled={disabled}
      />
      {secondaryActionLabel && (onSecondaryAction || onSecondaryActionPressStart || onSecondaryActionPressEnd) ? (
        <button
          type="button"
          className={secondaryActionClassName}
          title={secondaryActionTitle}
          aria-label={secondaryActionTitle}
          disabled={secondaryActionDisabled ?? disabled}
          onClick={onSecondaryAction}
          onPointerDown={(event) => {
            if (!onSecondaryActionPressStart || event.button !== 0 || activePress.current !== null) return;
            event.preventDefault();
            activePress.current = event.pointerId;
            event.currentTarget.setPointerCapture(event.pointerId);
            void onSecondaryActionPressStart();
          }}
          onPointerUp={(event) => finishPress(event.pointerId)}
          onPointerCancel={(event) => finishPress(event.pointerId, true)}
          onLostPointerCapture={(event) => finishPress(event.pointerId, true)}
          onBlur={() => finishPress("keyboard", true)}
          onKeyDown={(event) => {
            if (!onSecondaryActionPressStart || (event.key !== " " && event.key !== "Enter")) return;
            event.preventDefault();
            if (event.repeat || activePress.current !== null) return;
            activePress.current = "keyboard";
            void onSecondaryActionPressStart();
          }}
          onKeyUp={(event) => {
            if (event.key !== " " && event.key !== "Enter") return;
            if (activePress.current !== "keyboard") return;
            event.preventDefault();
            finishPress("keyboard");
          }}
        >
          {secondaryActionLabel}
        </button>
      ) : null}
      <button type="submit" disabled={disabled || !value.trim()}>
        {submitLabel}
      </button>
    </form>
  );
}
