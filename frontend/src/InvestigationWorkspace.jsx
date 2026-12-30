import React, { useCallback, useState } from 'react';
import { Icon } from './ui.jsx';
import { newId } from './caseUi.jsx';
import { useAnalysisStatus } from './AnalysisReview.jsx';
import { EditorCases, JournalistCases, MaterialFeed } from './CaseWorkspace.jsx';
import ArticleWorkspace from './ArticleWorkspace.jsx';

export default function InvestigationWorkspace({ api, config, role, initialTarget, onNavigate, onAccessProblem, onLegacy, onDirtyChange }) {
  const isEditor = role === 'editor';
  const assistant = useAnalysisStatus(api, isEditor);
  const [analysisRequest, setAnalysisRequest] = useState(null);
  const initialSection = initialTarget?.section || (isEditor ? 'feed' : 'cases');
  const [section, setSection] = useState(!isEditor && initialSection === 'feed' ? 'cases' : initialSection);
  const [caseId, setCaseId] = useState(initialTarget?.caseId || null);
  const [articleId, setArticleId] = useState(initialTarget?.articleId || null);
  const [dirty, setDirty] = useState(false);
  const markDirty = useCallback((value) => { setDirty(value); onDirtyChange?.(value); }, [onDirtyChange]);
  function remember(nextSection, nextCase = caseId, nextArticle = articleId) { onNavigate({ section: nextSection, caseId: nextCase, articleId: nextArticle }); }
  function select(next) { if (dirty) return; setSection(next); remember(next); }
  function openCase(id, prepare = false) { if (dirty) return; setAnalysisRequest(prepare ? { caseId: id, key: newId('analysis') } : null); setCaseId(id); setSection('cases'); remember('cases', id); }
  function openArticle(id) { if (dirty) return; setArticleId(id); setSection('articles'); remember('articles', caseId, id); }
  const noteCase = useCallback((id) => { setCaseId(id); onNavigate({ section: 'cases', caseId: id, articleId }); }, [articleId, onNavigate]);
  const noteArticle = useCallback((id) => { setArticleId(id); onNavigate({ section: 'articles', caseId, articleId: id }); }, [caseId, onNavigate]);
  return <>
    <nav className="workbench-navigation" aria-label="Кроки роботи RuANAL">{isEditor && <button type="button" aria-current={section === 'feed' ? 'page' : undefined} onClick={() => select('feed')} disabled={dirty}><span className="workbench-step" aria-hidden="true">1</span>Дописи</button>}<button type="button" aria-current={section === 'cases' ? 'page' : undefined} onClick={() => select('cases')} disabled={dirty}><span className="workbench-step" aria-hidden="true">{isEditor ? '2' : <Icon name="search" size={17} />}</span>{isEditor ? 'Перевірка' : 'Погоджені перевірки'}</button><button type="button" aria-current={section === 'articles' ? 'page' : undefined} onClick={() => select('articles')} disabled={dirty}><span className="workbench-step" aria-hidden="true">{isEditor ? '3' : <Icon name="document" size={17} />}</span>{isEditor ? 'Стаття' : 'Мої статті'}</button><details className="workbench-tools"><summary>Додатково</summary><button type="button" className="legacy-navigation" onClick={onLegacy} disabled={dirty}>Попередній екран порівняння</button></details></nav>
    {section === 'feed' && isEditor ? <MaterialFeed api={api} demoMode={config.demo_mode} assistant={assistant} onOpenCase={openCase} />
      : section === 'articles' ? <ArticleWorkspace api={api} config={config} role={role} initialId={articleId} onNavigate={noteArticle} onOpenCase={openCase} onDirtyChange={markDirty} onAccessProblem={onAccessProblem} />
        : isEditor ? <EditorCases api={api} initialId={caseId} onNavigate={noteCase} onDirtyChange={markDirty} assistant={assistant} analysisRequest={analysisRequest} onAnalysisConsumed={() => setAnalysisRequest(null)} onOpenArticle={openArticle} onAccessProblem={onAccessProblem} />
          : <JournalistCases api={api} config={config} initialId={caseId} onNavigate={noteCase} onOpenArticle={openArticle} onAccessProblem={onAccessProblem} />}
  </>;
}
