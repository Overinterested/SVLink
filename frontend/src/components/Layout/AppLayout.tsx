import { Link, Outlet, useLocation } from 'react-router-dom';
import { BarChartOutlined, CloseOutlined, FileSearchOutlined, MailOutlined, MenuOutlined, QuestionCircleOutlined, TagsOutlined } from '@ant-design/icons';
import { Button, Drawer } from 'antd';
import { useEffect, useState } from 'react';
import '../../App.css';
import { ENABLE_GWAS } from '../../utils/features';
import teamLogo from '../../assets/human-population-omics-group.svg';
import svlinkLogo from '../../assets/svlink-logo.png';

export default function AppLayout() {
  const location = useLocation();
  const [menuOpen, setMenuOpen] = useState(false);
  useEffect(() => {
    try { localStorage.removeItem('sdfa.recentTasks'); } catch { /* Storage may be unavailable. */ }
  }, []);
  const active = (path: string) => path === '/' ? location.pathname === '/' : location.pathname.startsWith(path);
  const brand = <><img className="sdfa-header-logo-icon" src={svlinkLogo} alt="" width={36} height={46} /><span>SVLink</span></>;
  const navItems = <><Link onClick={() => setMenuOpen(false)} className={active('/') ? 'active' : ''} to="/">Home</Link><Link onClick={() => setMenuOpen(false)} className={active('/submit/annotate') ? 'active' : ''} to="/submit/annotate"><TagsOutlined /> Annotation</Link>{ENABLE_GWAS && <Link onClick={() => setMenuOpen(false)} className={active('/submit/gwas') ? 'active' : ''} to="/submit/gwas"><BarChartOutlined /> Population GWAS</Link>}<Link onClick={() => setMenuOpen(false)} className={active('/results') || active('/monitor') || active('/summary') ? 'active' : ''} to="/results"><FileSearchOutlined /> Results</Link><Link onClick={() => setMenuOpen(false)} className={active('/help') ? 'active' : ''} to="/help"><QuestionCircleOutlined /> Help</Link><Link onClick={() => setMenuOpen(false)} className={active('/contact') ? 'active' : ''} to="/contact"><MailOutlined /> Contact</Link></>;
  return <div style={{ minHeight: '100vh', display: 'flex', flexDirection: 'column' }}><header className="sdfa-header"><div className="sdfa-header-inner"><Link to="/" className="sdfa-header-logo">{brand}</Link><nav className="sdfa-header-nav">{navItems}</nav><Button className="sdfa-mobile-menu" type="text" icon={menuOpen ? <CloseOutlined /> : <MenuOutlined />} aria-label="Open navigation" onClick={() => setMenuOpen((open) => !open)} /></div></header><Drawer className="sdfa-mobile-drawer" title={<span className="sdfa-header-logo">{brand}</span>} placement="right" open={menuOpen} onClose={() => setMenuOpen(false)}>{navItems}</Drawer><main style={{ flex: 1 }}><div className="sdfa-main-inner"><Outlet /></div></main>
    <footer className="sdfa-footer"><div className="sdfa-footer-inner">
      <div className="sdfa-footer-grid">
        <section aria-labelledby="footer-website"><h2 id="footer-website">ABOUT THE WEBSITE</h2><p>SVLink brings genes, regulatory regions, known SVs and single-site annotations together for structural variant interpretation. Explore matches, inspect source records and export selected results.</p><p className="sdfa-footer-access">Free to use. No login required.</p><nav className="sdfa-footer-links" aria-label="Website links"><Link to="/">Home</Link><Link to="/submit/annotate">Annotation</Link><Link to="/results">Results</Link><Link to="/help">Help</Link><Link to="/contact">Contact</Link><a href="https://github.com/Overinterested/SVLink">GitHub</a></nav></section>
        <section aria-labelledby="footer-team"><h2 id="footer-team">ABOUT US</h2><p className="sdfa-footer-team">Human Population Omics Group<br />School of Life Sciences<br />Fudan University</p><img className="sdfa-footer-logo" src={teamLogo} alt="Human Population Omics Group" width="288" height="64" loading="lazy" /></section>
      </div>
      <div className="sdfa-footer-bottom">© {new Date().getFullYear()} Human Population Omics Group · Fudan University<br /><a href="https://creativecommons.org/licenses/by-sa/4.0/" target="_blank" rel="noopener noreferrer">Source code and documentation: CC BY-SA 4.0</a>. Third-party resources retain their original terms.</div>
    </div></footer>
  </div>;
}
