import { Link } from 'react-router-dom'
import { Mic, User, Mail, Lock, ArrowLeft, Eye, EyeOff, CheckCircle } from 'lucide-react'
import { useState } from 'react'

const PERKS = [
  'Unlimited recordings',
  'AI-powered summaries',
  'PDF report export',
  'Full transcript search',
]

export default function Register() {
  const [showPw, setShowPw] = useState(false)

  return (
    <div className="auth-page">
      {/* Back */}
      <Link to="/" className="btn btn-ghost btn-sm auth-back">
        <ArrowLeft size={14} /> Back
      </Link>

      <div className="auth-card" style={{ maxWidth: 480 }}>
        {/* Logo */}
        <div className="auth-logo">
          <span className="auth-logo-icon">
            <Mic size={18} color="#fff" />
          </span>
          Clario
        </div>

        {/* Heading */}
        <div className="auth-heading">
          <h1>Create your account</h1>
          <p>Start summarising meetings in minutes</p>
        </div>

        {/* Perks */}
        <div style={{
          display: 'flex', flexWrap: 'wrap', gap: '8px 24px',
          marginBottom: 24, justifyContent: 'center',
        }}>
          {PERKS.map((p) => (
            <span key={p} style={{
              display: 'flex', alignItems: 'center', gap: 6,
              fontSize: '0.8125rem', color: 'var(--text-2)',
            }}>
              <CheckCircle size={13} color="var(--green)" />
              {p}
            </span>
          ))}
        </div>

        {/* Form */}
        <form className="auth-form" onSubmit={(e) => e.preventDefault()}>
          {/* Full name */}
          <div className="form-group">
            <label className="form-label">Full name</label>
            <div className="form-input-icon-wrap">
              <User size={15} className="form-input-icon" />
              <input
                type="text"
                className="form-input"
                placeholder="Jane Doe"
                autoComplete="name"
              />
            </div>
          </div>

          {/* Email */}
          <div className="form-group">
            <label className="form-label">Work email</label>
            <div className="form-input-icon-wrap">
              <Mail size={15} className="form-input-icon" />
              <input
                type="email"
                className="form-input"
                placeholder="jane@company.com"
                autoComplete="email"
              />
            </div>
          </div>

          {/* Password */}
          <div className="form-group">
            <label className="form-label">Password</label>
            <div className="form-input-icon-wrap" style={{ position: 'relative' }}>
              <Lock size={15} className="form-input-icon" />
              <input
                type={showPw ? 'text' : 'password'}
                className="form-input"
                placeholder="Min. 8 characters"
                autoComplete="new-password"
                style={{ paddingRight: 40 }}
              />
              <button
                type="button"
                className="btn-icon"
                onClick={() => setShowPw((p) => !p)}
                style={{ position: 'absolute', right: 4, top: '50%', transform: 'translateY(-50%)' }}
              >
                {showPw ? <EyeOff size={15} /> : <Eye size={15} />}
              </button>
            </div>
            <p style={{ fontSize: '0.75rem', color: 'var(--text-3)', marginTop: 4 }}>
              Use at least 8 characters, one number, and one symbol.
            </p>
          </div>

          {/* Terms */}
          <label style={{ display: 'flex', alignItems: 'flex-start', gap: 8, cursor: 'pointer' }}>
            <input type="checkbox" style={{ accentColor: 'var(--accent)', width: 15, height: 15, marginTop: 2 }} />
            <span style={{ fontSize: '0.8125rem', color: 'var(--text-2)', lineHeight: 1.5 }}>
              I agree to the{' '}
              <a href="#" style={{ color: 'var(--accent-bright)' }}>Terms of Service</a>
              {' '}and{' '}
              <a href="#" style={{ color: 'var(--accent-bright)' }}>Privacy Policy</a>
            </span>
          </label>

          {/* Submit */}
          <button type="submit" className="btn btn-primary auth-submit">
            Create account — it's free
          </button>
        </form>

        {/* Footer */}
        <p className="auth-footer">
          Already have an account?{' '}
          <Link to="/login">Sign in</Link>
        </p>
      </div>
    </div>
  )
}