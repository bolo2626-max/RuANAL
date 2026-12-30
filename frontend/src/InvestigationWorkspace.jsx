import React, { useCallback, useState } from 'react';
import { Icon, Notice } from './ui.jsx';
import { EditorCases, JournalistCases, MaterialFeed } from './CaseWorkspace.jsx';
import ArticleWorkspace from './ArticleWorkspace.jsx';

export default function InvestigationWorkspace({ api, config, role, initialTarget, onNavigate, onAccessProblem, onLegacy, onDirtyChange }) {
  const isEditor = role === 'editor';
  const initialSection = initialTarget?.section || (isEditor ? 'feed' : 'cases');
  const [section, setSection] = useState(!isEditor && initialSection === 'feed' ? 'cases' : initialSection);
  const [caseId, setCaseId] = useState(initialTarget?.caseId || null);
  const [articleId, setArticleId] = useState(initialTarget?.articleId || null);
  const [dirty, setDirty] = useState(false);
  const markDirty = useCallback((value) => { setDirty(value); onDirtyChange?.(value); }, [onDirtyChange]);
  function remember(nextSection, nextCase = caseId, nextArticle = articleId) { onNavigate({ section: nextSection, caseId: nextCase, articleId: nextArticle }); }
  function select(next) { if (dirty) return; setSection(next); remember(next); }
  function openCase(id) { if (dirty) return; setCaseId(id); setSection('cases'); remember('cases', id); }
  function openArticle(id) { if (dirty) return; setArticleId(id); setSection('articles'); remember('articles', caseId, id); }
  const noteCase = useCallback((id) => { setCaseId(id); onNavigate({ section: 'cases', caseId: id, articleId }); }, [articleId, onNavigate]);
  const noteArticle = useCallback((id) => { setArticleId(id); onNavigate({ section: 'articles', caseId, articleId: id }); }, [caseId, onNavigate]);
  return <>
    <nav className="workbench-navigation" aria-label="Этапы работы RuANAL">{isEditor && <button type="button" aria-current={section === 'feed' ? 'page' : undefined} onClick={() => select('feed')} disabled={dirty}><Icon name="source" size={17} />Материалы RU и UA</button>}<button type="button" aria-current={section === 'cases' ? 'page' : undefined} onClick={() => select('cases')} disabled={dirty}><Icon name="search" size={17} />{isEditor ? 'Разборы эпизодов' : 'Утверждённые разборы'}</button><button type="button" aria-current={section === 'articles' ? 'page' : undefined} onClick={() => select('articles')} disabled={dirty}><Icon name="document" size={17} />{isEditor ? 'Проверка материалов' : 'Мои материалы'}</button><button type="button" className="legacy-navigation" onClick={onLegacy} disabled={dirty}>Технический пилот</button></nav>
    {section === 'feed' && isEditor ? <MaterialFeed api={api} demoMode={config.demo_mode} onOpenCase={openCase} />
      : section === 'articles' ? <ArticleWorkspace api={api} config={config} role={role} initialId={articleId} onNavigate={noteArticle} onOpenCase={openCase} onDirtyChange={markDirty} onAccessProblem={onAccessProblem} />
        : isEditor ? <EditorCases api={api} initialId={caseId} onNavigate={noteCase} onDirtyChange={markDirty} />
          : <JournalistCases api={api} config={config} initialId={caseId} onNavigate={noteCase} onOpenArticle={openArticle} onAccessProblem={onAccessProblem} />}
  </>;
}
