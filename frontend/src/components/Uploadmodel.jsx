import { useState } from 'react'
import { X, UploadCloud, Mic, FileAudio, Film, ArrowRight } from 'lucide-react'

export default function UploadModal({ onClose }) {
  const [tab, setTab] = useState('upload') // 'upload' | 'record'

  return (
    <div className="modal-overlay" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal-card">
        {/* Header */}
        <div className="modal-header">
          <div>
            <h2>New meeting</h2>
            <p>Upload a file or record directly from your browser</p>
          </div>
          <button className="btn-icon" onClick={onClose}>
            <X size={18} />
          </button>
        </div>

        {/* Tabs */}
        <div className="upload-tabs">
          <button
            className={`upload-tab ${tab === 'upload' ? 'active' : ''}`}
            onClick={() => setTab('upload')}
          >
            <UploadCloud size={15} />
            Upload file
          </button>
          <button
            className={`upload-tab ${tab === 'record' ? 'active' : ''}`}
            onClick={() => setTab('record')}
          >
            <Mic size={15} />
            Live recording
          </button>
        </div>

        {/* Upload tab */}
        {tab === 'upload' && (
          <div className="dropzone">
            <div className="dropzone-icon">
              <UploadCloud size={24} />
            </div>
            <h3>Drop your file here</h3>
            <p>or <span style={{ color: 'var(--accent-bright)', fontWeight: 500 }}>browse to choose</span> from your computer</p>
            <div className="dropzone-formats">
              {['MP3', 'WAV', 'M4A', 'MP4', 'MOV'].map((f) => (
                <span key={f} className="format-chip">{f}</span>
              ))}
            </div>
          </div>
        )}

        {/* Record tab */}
        {tab === 'record' && (
          <div className="record-zone">
            <div className="record-btn-wrap">
              <button className="record-pulse-btn">
                <Mic size={28} />
              </button>
              <p className="record-label">Click to start recording</p>
              <div style={{ display: 'flex', gap: 8 }}>
                <span className="badge badge-muted">
                  <FileAudio size={11} /> Audio
                </span>
                <span className="badge badge-muted">
                  <Film size={11} /> Screen + audio
                </span>
              </div>
            </div>
          </div>
        )}

        {/* Footer */}
        <div className="modal-footer">
          <p className="body-sm" style={{ color: 'var(--text-3)' }}>
            Max file size: 500 MB
          </p>
          <div style={{ display: 'flex', gap: 8 }}>
            <button className="btn btn-ghost btn-sm" onClick={onClose}>Cancel</button>
            <button className="btn btn-primary btn-sm">
              {tab === 'upload' ? 'Upload & process' : 'Start recording'}
              <ArrowRight size={14} />
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}