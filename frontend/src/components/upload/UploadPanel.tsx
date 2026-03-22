/**
 * UploadPanel component.
 *
 * Provides a drag-and-drop / file-picker interface for uploading a plain-text
 * novel file (.txt) to the backend.  After upload it switches to showing a
 * progress indicator that polls the processing status until complete.
 *
 * State machine:
 *   idle → uploading → processing (polling) → complete | error
 *
 * Uses:
 *  - useUploadNovel()   mutation hook
 *  - useNovelStatus()   polling hook
 *  - useNovelStore      to set the active novel on completion
 */

import type { FC } from 'react'

interface UploadPanelProps {
  /** Called when a novel finishes processing so the parent can switch views. */
  onComplete?: (novelId: string) => void
}

const UploadPanel: FC<UploadPanelProps> = ({ onComplete: _onComplete }) => {
  // TODO: implement drag-drop zone, file validation, upload mutation,
  //       status polling progress bar, and error display

  return (
    <div className="upload-panel">
      <p>Upload panel — not yet implemented</p>
    </div>
  )
}

export default UploadPanel
