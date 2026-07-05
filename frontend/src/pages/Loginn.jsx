import { Link } from 'react-router-dom'
import { Mic, Mail, Lock, ArrowLeft, Eye, EyeOff } from 'lucide-react'
import { useState } from 'react'

export default function Login() {
  const [showPw, setShowPw] = useState(false)

  return (
    <div className="auth-page">
      {/* Back link */}
      <Link to="/" className="btn btn-ghost btn-sm auth-back">
        <ArrowLeft size={14} /> Back
      </Link>

      <div className="auth-card">
        {/* Logo */}
        <div className="auth-logo">
          <span className="auth-logo-icon">
            <Mic size={18} color="#fff" />
          </span>
          Clario
        </div>

        {/* Heading */}
        <div className="auth-heading">
          <h1>Welcome back</h1>
          <p>Sign in to access your meeting history</p>
        </div>

        {/* Form */}
        <form className="auth-form" onSubmit={(e) => e.preventDefault()}>
          {/* Email */}
          <div className="form-group">
            <label className="form-label">Email</label>
            <div className="form-input-icon-wrap">
              <Mail size={15} className="form-input-icon" />
              <input
                type="email"
                className="form-input"
                placeholder="you@company.com"
                autoComplete="email"
              />
            </div>
          </div>

          {/* Password */}
          <div className="form-group">
            <div style={{ display: 'flex', justifyContent: 'space-between' }}>
              <label className="form-label">Password</label>
              <a href="#" style={{ fontSize: '0.8125rem', color: 'var(--accent-bright)' }}>
                Forgot password?
              </a>
            </div>
            <div className="form-input-icon-wrap" style={{ position: 'relative' }}>
              <Lock size={15} className="form-input-icon" />
              <input
                type={showPw ? 'text' : 'password'}
                className="form-input"
                placeholder="••••••••"
                autoComplete="current-password"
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
          </div>

          {/* Remember me */}
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer' }}>
            <input type="checkbox" style={{ accentColor: 'var(--accent)', width: 15, height: 15 }} />
            <span style={{ fontSize: '0.875rem', color: 'var(--text-2)' }}>Keep me signed in</span>
          </label>

          {/* Submit */}
          <button type="submit" className="btn btn-primary auth-submit">
            Sign in
          </button>
        </form>

        {/* Footer */}
        <p className="auth-footer">
          No account yet?{' '}
          <Link to="/register">Create one free</Link>
        </p>
      </div>
    </div>
  )
}