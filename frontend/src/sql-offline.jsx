import React from 'react';
import {createRoot} from 'react-dom/client';
import 'bootstrap/dist/css/bootstrap.min.css';
import './styles.css';
import './console.css';
import './insights.css';
import {SqlImpact} from './SqlImpact.jsx';
createRoot(document.getElementById('root')).render(<main className="workspace offline">
  <header className="offline-brand"><b>Data<span>Afterlife</span></b><small>Offline review / No database connection</small></header>
  <SqlImpact offline/>
</main>);
