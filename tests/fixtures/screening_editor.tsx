import React,{useState} from 'react';
import {createRoot} from 'react-dom/client';
import '../../web/app/src/i18n.ts';
import '../../static/vendor/web-app/base.css';
import '../../web/app/src/shell.css';
import '../../web/app/src/configuration/editor.css';
import {AppTheme} from '../../web/app/src/components/app-theme.tsx';
import {useStrategyEditor} from '../../web/app/src/configuration/strategy-editor.tsx';
import {ResultView} from '../../web/app/src/components/result-view.tsx';
function App(){const [text,setText]=useState(JSON.stringify((window as any).fixture.configuration));
const [view,setView]=useState<any>({page:'strategy',id:'binding:screening'});
const editor=useStrategyEditor({scope:'isolated-source-owner-test',text,onChange:setText,view,navigate:setView});
(window as any).editorDraft=text;
return <main style={{maxWidth:1000,margin:'auto',padding:16}}><h1>真实策略编辑器隔离验收</h1>{editor.content}<p id='valid'>{String(!editor.invalid)}</p><div id='result'><ResultView value={(window as any).fixture.result||{}}/></div></main>}
createRoot(document.getElementById('root')!).render(<AppTheme><App/></AppTheme>);
