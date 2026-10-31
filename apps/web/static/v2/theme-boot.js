// Solo lee la apariencia V2. Las páginas auxiliares no alteran las preferencias V1.
try {
 const prefs=JSON.parse(localStorage.getItem('otea.v2.preferences') || '{}');
 document.documentElement.dataset.theme=prefs.theme || 'dark';
 document.documentElement.dataset.motion=prefs.motion?'reduced':'normal';
}catch{document.documentElement.dataset.theme='dark';}
