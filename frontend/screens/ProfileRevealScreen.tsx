"use client";

import { useRef, useState } from "react";
import { ProfileCard } from "@/components/ProfileCard";
import { uploadUserPhoto } from "@/lib/api";
import type { SelfCard, UserProfile } from "@/lib/types";

interface ProfileRevealScreenProps {
  sessionId: string;
  profile: UserProfile;
  currentSelf: SelfCard;
  allowPhotoUpload?: boolean;
  onContinue: () => void;
}

export function ProfileRevealScreen({
  sessionId,
  profile,
  currentSelf,
  allowPhotoUpload = true,
  onContinue,
}: ProfileRevealScreenProps) {
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [uploadState, setUploadState] = useState<"idle" | "uploading" | "done" | "error">("idle");

  async function handleFileChange(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;

    // Show local preview immediately
    const objectUrl = URL.createObjectURL(file);
    setPreview(objectUrl);
    setUploadState("uploading");

    try {
      await uploadUserPhoto(sessionId, file);
      setUploadState("done");
    } catch {
      setUploadState("error");
    }
  }

  return (
    <section className="exploration-screen">
      <header className="exploration-heading">
        <h1>Your starting point</h1>
        <button type="button" onClick={onContinue} className="exploration-primary">
          Choose a path <span aria-hidden="true">→</span>
        </button>
      </header>
      <ProfileCard profile={profile} focus={currentSelf.optimizationGoal} />

      {allowPhotoUpload && process.env.NEXT_PUBLIC_ENABLE_GENERATED_AVATARS === "true" && (
        <div className="photo-upload-section">
          <p className="photo-upload-label">
            Add a photo of yourself — future selves will be generated with your likeness.
          </p>

          <div className="photo-upload-row">
            {preview ? (
              <img src={preview} alt="Your reference photo" className="photo-preview" />
            ) : (
              <div className="photo-preview-placeholder" aria-hidden="true">
                <span>?</span>
              </div>
            )}

            <div className="photo-upload-controls">
              <button
                type="button"
                className="ghost-button"
                onClick={() => fileInputRef.current?.click()}
                disabled={uploadState === "uploading"}
              >
                {preview ? "Change photo" : "Upload photo"}
              </button>

              {uploadState === "uploading" && (
                <span className="photo-status">Uploading…</span>
              )}
              {uploadState === "done" && (
                <span className="photo-status photo-status-ok">Saved</span>
              )}
              {uploadState === "error" && (
                <span className="photo-status photo-status-err">Upload failed — you can continue without it.</span>
              )}
            </div>
          </div>

          <input
            ref={fileInputRef}
            type="file"
            accept="image/jpeg,image/png,image/webp"
            className="visually-hidden"
            onChange={handleFileChange}
          />
        </div>
      )}

    </section>
  );
}
