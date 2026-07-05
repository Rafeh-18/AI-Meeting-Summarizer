import { Link, useLocation } from 'react-router-dom'
import {
  LayoutDashboard, Video, FileText, BarChart2,
  Settings, LogOut, Mic, MessageSquare, Download,
} from 'lucide-react'

const NAV = [
  {
    label: 'Main',
    items: [
      { to: '/dashboard',     icon: LayoutDashboard, label: 'Dashboard',    badge: null },
      { to: '/meetings',      icon: Video,           label: 'Meetings',     badge: '3'  },
      { to: '/transcripts',   icon: FileText,        label: 'Transcripts',  badge: null },
    ],
  },
  {
    label: 'Tools',
    items: [
      { to: '/chat',          icon: MessageSquare,   label: 'AI Chat',      badge: null },
      { to: '/reports',       icon: Download,        label: 'Reports',      badge: null },
      { to: '/analytics',     icon: BarChart2,       label: 'Analytics',    badge: null },
    ],
  },
  {
    label: 'Account',
    items: [
      { to: '/settings',      icon: Settings,        label: 'Settings',     badge: null },
    ],
  },
]

export default function Sidebar() {
  const { pathname } = useLocation()

  return (
    <aside className="sidebar">
      {/* Logo */}
      <div className="sidebar-header">
        <span className="sidebar-logo-icon">
          <Mic size={15} color="#fff" />
        </span>
        Clario
      </div>

      {/* Navigation */}
      <nav className="sidebar-nav">
        {NAV.map((section) => (
          <div key={section.label}>
            <p className="nav-section-label">{section.label}</p>
            {section.items.map(({ to, icon: Icon, label, badge }) => (
              <Link
                key={to}
                to={to}
                className={`sidebar-link ${pathname === to ? 'active' : ''}`}
              >
                <Icon className="link-icon" size={16} />
                {label}
                {badge && <span className="link-badge">{badge}</span>}
              </Link>
            ))}
          </div>
        ))}
      </nav>

      {/* User footer */}
      <div className="sidebar-footer">
        <div className="user-chip">
          <div className="user-avatar">RM</div>
          <div className="user-info">
            <p className="user-name">Rafeh Maddouri</p>
            <p className="user-email">rafeh@example.com</p>
          </div>
          <button className="btn-icon" style={{ marginLeft: 'auto' }} title="Sign out">
            <LogOut size={14} />
          </button>
        </div>
      </div>
    </aside>
  )
}