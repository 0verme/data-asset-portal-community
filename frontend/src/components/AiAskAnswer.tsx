import type { ReactNode } from "react";
import Markdown, { type Components } from "react-markdown";
import remarkBreaks from "remark-breaks";
import remarkGfm from "remark-gfm";
import { useTranslation } from "react-i18next";

const remarkPlugins = [remarkGfm, remarkBreaks];
const answerElements: Components = {
  h1: ({ children }) => <h3>{children}</h3>,
  h2: ({ children }) => <h4>{children}</h4>,
  h3: ({ children }) => <h5>{children}</h5>,
  h4: ({ children }) => <h6>{children}</h6>,
  h5: ({ children }) => <h6>{children}</h6>,
  h6: ({ children }) => <h6>{children}</h6>,
  // Navigation remains attached to verified catalog citations. Model output
  // may describe URLs or images without creating links or network requests.
  a: ({ children }) => <>{children}</>,
  img: ({ alt }) => <>{alt}</>,
  pre: ({ children }) => <AnswerScrollRegion kind="code"><pre>{children}</pre></AnswerScrollRegion>,
  table: ({ children }) => <AnswerScrollRegion kind="table"><table>{children}</table></AnswerScrollRegion>,
};

function AnswerScrollRegion({ kind, children }: { kind: "table" | "code"; children: ReactNode }) {
  const { t } = useTranslation();
  return (
    <div className="sp-ai-answer-scroll" tabIndex={0} role="region" aria-label={t(`aiAsk.markdown.${kind}`)}>
      {children}
    </div>
  );
}

export function AiAskAnswer({ answer, label }: { answer: string; label: string }) {
  return (
    <section className="sp-ai-summary" aria-label={label}>
      <Markdown remarkPlugins={remarkPlugins} components={answerElements}>
        {answer}
      </Markdown>
    </section>
  );
}
