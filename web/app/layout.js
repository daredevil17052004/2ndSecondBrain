import './style.css';

export const metadata = {
  title: 'Second Brain · Your knowledge workspace',
  description: 'A personal workspace for your notes, sources and questions.',
};

export default function Layout({ children }) {
  return <html lang="en"><body>{children}</body></html>;
}
