import { Cormorant_Garamond, Jost } from 'next/font/google'
import './globals.css'

const serif = Cormorant_Garamond({ subsets: ['latin'], weight: ['500', '600'], variable: '--serif' })
const sans = Jost({ subsets: ['latin'], weight: ['400', '500', '600'], variable: '--sans' })

export const metadata = { title: 'Fadwa · Operación', robots: { index: false, follow: false } }

export default function Layout({ children }) {
  return (
    <html lang="es-CL" className={`${serif.variable} ${sans.variable}`}>
      <body>{children}</body>
    </html>
  )
}
