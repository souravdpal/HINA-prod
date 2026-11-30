"use client";
import { useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, X } from "lucide-react";
import type { Part } from "../state";
import { ImagePart } from "./ImagePart";

type ImageItem = Extract<Part, { kind: "image" }>;
export type ImageSize = "small" | "medium" | "large";

interface Props {
  images: ImageItem[];
  live: boolean;
  size: ImageSize;
  onSizeChange: (size: ImageSize) => void;
}

function getDomain(url: string) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "Image source";
  }
}

export function ImageGallery({ images, live, size, onSizeChange }: Props) {
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  const [visibleCount, setVisibleCount] = useState(48);
  const [failedImageId, setFailedImageId] = useState<string | null>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const selectedImage = selectedIndex === null ? undefined : images[selectedIndex];
  const lightboxFailed = selectedImage?.id === failedImageId;
  const isOpen = selectedIndex !== null;
  const visibleImages = images.slice(0, visibleCount);

  useEffect(() => {
    if (!isOpen) return;
    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const previousOverflow = document.body.style.overflow;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setSelectedIndex(null);
      if (event.key === "ArrowLeft") {
        setSelectedIndex((index) => index === null ? null : (index - 1 + images.length) % images.length);
      }
      if (event.key === "ArrowRight") {
        setSelectedIndex((index) => index === null ? null : (index + 1) % images.length);
      }
    };
    document.addEventListener("keydown", onKeyDown);
    document.body.style.overflow = "hidden";
    closeButton.current?.focus();
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = previousOverflow;
      previousFocus?.focus();
    };
  }, [isOpen, images.length]);

  return (
    <>
      <section
        className="image-gallery-shell"
        id={`image-results-${images[0]?.id ?? "gallery"}`}
        aria-label="Image results"
      >
        <header className="image-gallery-head">
          <div className="image-gallery-title">
            <strong>Image results</strong>
            <span>{images.length}{live ? " · Updating" : ""}</span>
          </div>
          <div className="image-size-control" role="group" aria-label="Image display size">
            {(["small", "medium", "large"] as const).map((nextSize) => (
              <button
                type="button"
                key={nextSize}
                aria-pressed={size === nextSize}
                onClick={() => onSizeChange(nextSize)}
              >
                {nextSize[0].toUpperCase() + nextSize.slice(1)}
              </button>
            ))}
          </div>
        </header>
        <div className="image-gallery" data-size={size} role="list" aria-label="Images">
          {visibleImages.map((image, index) => (
            <div className="image-tile" key={image.id} role="listitem">
              <ImagePart part={image} onOpen={() => setSelectedIndex(index)} />
            </div>
          ))}
        </div>
        {visibleCount < images.length && (
          <button
            type="button"
            className="image-gallery-load-more"
            onClick={() => setVisibleCount((count) => Math.min(images.length, count + 48))}
          >
            Load more ({images.length - visibleCount} remaining)
          </button>
        )}
      </section>

      {selectedImage && (
        <div className="image-lightbox" role="dialog" aria-modal="true" aria-label="Image viewer">
          <button
            type="button"
            className="image-lightbox-backdrop"
            aria-label="Close image viewer"
            onClick={() => setSelectedIndex(null)}
          />
          <div className="image-lightbox-panel">
            <header className="image-lightbox-head">
              <span>{selectedIndex! + 1} of {images.length}</span>
              <button ref={closeButton} type="button" onClick={() => setSelectedIndex(null)} aria-label="Close image viewer">
                <X size={18} aria-hidden />
              </button>
            </header>
            <div className="image-lightbox-media">
              {lightboxFailed ? (
                <span className="image-fallback"><span>Full-size image unavailable</span></span>
              ) : (
                /* eslint-disable-next-line @next/next/no-img-element */
                <img
                  key={selectedImage.id}
                  src={selectedImage.url}
                  alt={selectedImage.alt ?? ""}
                  decoding="async"
                  onError={() => setFailedImageId(selectedImage.id)}
                />
              )}
              {images.length > 1 && (
                <>
                  <button
                    type="button"
                    className="image-lightbox-nav image-lightbox-prev"
                    onClick={() => setSelectedIndex((index) => index === null ? null : (index - 1 + images.length) % images.length)}
                    aria-label="Previous image"
                  >
                    <ChevronLeft size={22} aria-hidden />
                  </button>
                  <button
                    type="button"
                    className="image-lightbox-nav image-lightbox-next"
                    onClick={() => setSelectedIndex((index) => index === null ? null : (index + 1) % images.length)}
                    aria-label="Next image"
                  >
                    <ChevronRight size={22} aria-hidden />
                  </button>
                </>
              )}
            </div>
            <footer className="image-lightbox-footer">
              <div>
                <strong>{selectedImage.caption ?? selectedImage.alt ?? "Image"}</strong>
                <span>{getDomain(selectedImage.url)}</span>
              </div>
              <a href={selectedImage.url} target="_blank" rel="noopener noreferrer">
                Open original <ChevronRight size={14} aria-hidden />
              </a>
            </footer>
          </div>
        </div>
      )}
    </>
  );
}
