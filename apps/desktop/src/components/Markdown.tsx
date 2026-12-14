import { Check, Copy } from "lucide-react";
import { memo, useState, type ReactNode } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeHighlight from "rehype-highlight";

function CodeBlock({ children, ...props }: { children?: ReactNode; className?: string }) {
  const [copied, setCopied] = useState(false);
  const language = props.className?.match(/language-(\w+)/)?.[1] ?? "text";
  const code = String(children ?? "").replace(/\n$/, "");
  const copy = async () => {
    await navigator.clipboard.writeText(code);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1400);
  };
  return (
    <div className="group relative my-3 overflow-hidden rounded-xl border border-[var(--border)] bg-[#080b0a]">
      <div className="flex items-center justify-between border-b border-white/5 bg-white/[0.035] px-3 py-1.5">
        <span className="font-mono text-[10px] uppercase tracking-wider text-white/35">{language}</span>
        <button
          type="button"
          onClick={copy}
          className="flex items-center gap-1.5 rounded px-1.5 py-1 text-[10px] text-white/45 transition hover:text-white"
        >
          {copied ? <Check size={12} /> : <Copy size={12} />}
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <pre className="overflow-x-auto p-3.5 text-[11.5px] leading-relaxed">
        <code className={props.className} {...props}>
          {children}
        </code>
      </pre>
    </div>
  );
}

const markdownComponents: Components = {
    pre({ children }) {
      return <>{children}</>;
    },
    code({ className, children, ...props }) {
      const isBlock = /language-/.test(className ?? "");
      if (isBlock) {
        return <CodeBlock className={className}>{children}</CodeBlock>;
      }
      return (
        <code className={className} {...props}>
          {children}
        </code>
      );
    },
    a({ href, children }) {
      return (
        <a
          href={href}
          onClick={(event) => {
            event.preventDefault();
            if (href && window.nexus?.openExternal) window.nexus.openExternal(href);
            else if (href) window.open(href, "_blank", "noopener,noreferrer");
          }}
        >
          {children}
        </a>
      );
    },
};

export const Markdown = memo(function Markdown({ content }: { content: string }) {
  return (
    <div className="prose-nexus">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[rehypeHighlight]}
        components={markdownComponents}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
});
