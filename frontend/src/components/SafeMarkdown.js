import React from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { safeMarkdownUrlTransform } from '../utils/safeContent';

const MarkdownLink = ({ href, children, title }) => {
  const safeHref = safeMarkdownUrlTransform(href || '');
  if (!safeHref) {
    return <span>{children}</span>;
  }
  const isExternal = /^https?:\/\//i.test(safeHref);
  return (
    <a
      href={safeHref}
      title={title}
      {...(isExternal ? { target: '_blank', rel: 'noopener noreferrer nofollow' } : {})}
    >
      {children}
    </a>
  );
};

const SafeMarkdown = ({ children }) => (
  <ReactMarkdown
    remarkPlugins={[remarkGfm]}
    urlTransform={safeMarkdownUrlTransform}
    components={{ a: MarkdownLink, img: () => null }}
  >
    {children}
  </ReactMarkdown>
);

export default SafeMarkdown;
