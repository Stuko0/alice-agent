export type Lang = 'es' | 'en';

export interface Feature { title: string; body: string }
export interface Step { title: string; body: string }
export interface Plan {
  name: string; price: string; period: string; note: string;
  features: string[]; cta: string; featured?: boolean;
}
export interface FaqItem { q: string; a: string }
export interface LegalSection { title: string; body: string[] }

export interface Site {
  meta: { title: string; description: string };
  nav: { gyms: string; athletes: string; pricing: string; download: string; panel: string };
  hero: {
    kicker: string; title: string; lead: string;
    primary: string; secondary: string;
    facts: { value: string; label: string }[];
  };
  problem: { kicker: string; title: string; lead: string; items: Feature[] };
  flow: { kicker: string; title: string; lead: string; steps: Step[] };
  gym: { kicker: string; title: string; lead: string; items: Feature[]; cta: string; note: string };
  athlete: { kicker: string; title: string; lead: string; items: Feature[]; cta: string };
  pricing: {
    kicker: string; title: string; lead: string; plans: Plan[];
    comparison: { label: string; values: string[] }[];
    headers: string[];
    payment: { title: string; body: string };
    note: string;
  };
  faq: { kicker: string; title: string; items: FaqItem[] };
  download: {
    kicker: string; title: string; lead: string; steps: Step[];
    requirements: string[]; apkNote: string; button: string;
  };
  legal: { title: string; updated: string; intro: string; sections: LegalSection[] };
  footer: { tagline: string; product: string; company: string; legal: string; contact: string; rights: string };
}

export const content: Record<Lang, Site> = {
  es: {
    meta: {
      title: 'Bar Path: programaciones de halterofilia para tu gimnasio',
      description: 'Sube las programaciones de tu gimnasio en PDF o enlace. Tus alumnos las reciben en la app, con o sin conexión, y tú controlas alumnos, cuotas y avisos desde el panel.',
    },
    nav: { gyms: 'Para gimnasios', athletes: 'Para atletas', pricing: 'Precios', download: 'Descargar', panel: 'Entrar al panel' },
    hero: {
      kicker: 'Programaciones de halterofilia, ordenadas',
      title: 'Tu gimnasio publica el ciclo. Tus alumnos lo tienen esa misma tarde.',
      lead: 'Una app para el atleta, un panel para el gimnasio y un PDF que deja de circular por WhatsApp. Sin servidores que montar y sin cambiar tu forma de programar.',
      primary: 'Pedir una demostración',
      secondary: 'Ver precios',
      facts: [
        { value: 'PDF o enlace', label: 'el formato que ya usas' },
        { value: 'Sin conexión', label: 'el ciclo queda en el teléfono' },
        { value: 'Hasta 40', label: 'alumnos en el plan inicial' },
        { value: 'Android 8+', label: 'APK firmada, sin tienda' },
      ],
    },
    problem: {
      kicker: 'Lo que pasa hoy',
      title: 'El ciclo se pierde entre capturas de pantalla y audios de 4 minutos',
      lead: 'No es un problema de disciplina. Es un problema de formato: el PDF pesa, el enlace caduca y la planilla de cuotas vive en un cuaderno que solo entiende una persona.',
      items: [
        { title: 'El PDF se reenvía seis veces', body: 'Cada semana alguien pide el archivo otra vez. La versión que entrena el grupo no siempre es la última que subió el entrenador.' },
        { title: 'El alumno no sabe si está al día', body: 'Las cuotas se anotan en papel o en una hoja de cálculo. Cuando hay duda, la respuesta llega por mensaje y depende de quién conteste.' },
        { title: 'El gimnasio no tiene historial', body: 'Si el entrenador se va, se lleva el archivo y la memoria de quién pagó. El gimnasio queda sin registro propio.' },
      ],
    },
    flow: {
      kicker: 'Cómo funciona',
      title: 'Tres pasos, ninguno nuevo para el entrenador',
      lead: 'El gimnasio conserva su método. La app solo se encarga de que llegue completo y a tiempo.',
      steps: [
        { title: 'El gimnasio sube el ciclo', body: 'Un PDF por bloque, con la revisión que corresponda. También se acepta un enlace si la programación ya vive en una hoja de cálculo o en un documento compartido.' },
        { title: 'El alumno se vincula con un código', body: 'El gimnasio genera un código de ocho caracteres. El alumno lo canjea una vez en la app y queda dentro del grupo correcto.' },
        { title: 'La programación aparece sola', body: 'Al abrir la app, el ciclo del gimnasio está descargado. Si no hay señal en el sótano, se abre igual.' },
      ],
    },
    gym: {
      kicker: 'Panel del gimnasio',
      title: 'Lo que administras sin abrir una hoja de cálculo',
      lead: 'El panel funciona en el navegador, también en el teléfono. No hay instalación ni servidor propio.',
      items: [
        { title: 'Programaciones', body: 'Sube el PDF o pega el enlace. Cada revisión queda fechada y asignada al grupo o al alumno que corresponda.' },
        { title: 'Alumnos', body: 'Alta, código de invitación, estado y dispositivo vinculado. Puedes revocar el acceso de un teléfono perdido sin tocar a los demás.' },
        { title: 'Mensualidades', body: 'Genera las cuotas del mes con un importe por defecto, marca los pagos por QR o transferencia y adjunta el número de comprobante.' },
        { title: 'Avisos', body: 'El panel señala cuotas vencidas, alumnos sin abrir la app en 30 días y programaciones sin revisión reciente.' },
      ],
      cta: 'Solicitar acceso de gimnasio',
      note: 'La suscripción se cobra por mes. QR y transferencia bancaria; también USDT y USDC si el gimnasio prefiere operar en dólares.',
    },
    athlete: {
      kicker: 'Para el atleta',
      title: 'Tu ciclo, tus marcas y tu gimnasio en el mismo teléfono',
      lead: 'La app sigue funcionando sin conexión. La programación se descarga cuando hay red y se queda en el dispositivo.',
      items: [
        { title: 'Sin cuenta de correo', body: 'El código de invitación es todo lo que necesitas. No hay registro con contraseña ni verificación por correo.' },
        { title: 'Lectura cómoda', body: 'El PDF se abre dentro de la app, con el tamaño de letra del sistema. Nada de buscar el archivo en la galería.' },
        { title: 'Historial de ciclos', body: 'Los bloques anteriores quedan disponibles. Si cambias de gimnasio, conservas lo que ya descargaste.' },
      ],
      cta: 'Descargar la app',
    },
    pricing: {
      kicker: 'Precios',
      title: 'Se paga por gimnasio, no por alumno',
      lead: 'El plan se elige por cantidad de alumnos activos y entrenadores. Cambiar de plan no requiere migrar nada.',
      plans: [
        {
          name: 'Inicio', price: '249', period: 'BOB al mes',
          note: 'Hasta 40 alumnos y 2 entrenadores.',
          features: ['Programaciones ilimitadas', 'Códigos de invitación', 'Mensualidades y comprobantes', 'Avisos básicos', 'Soporte por correo'],
          cta: 'Empezar con Inicio',
        },
        {
          name: 'Pro', price: '449', period: 'BOB al mes',
          note: 'Hasta 120 alumnos y 5 entrenadores.',
          features: ['Todo lo del plan Inicio', 'Asignación por grupo', 'Avisos de inactividad', 'Exportación de cuotas a CSV', 'Soporte prioritario'],
          cta: 'Empezar con Pro', featured: true,
        },
        {
          name: 'Gimnasio', price: '749', period: 'BOB al mes',
          note: 'Alumnos y entrenadores sin límite práctico.',
          features: ['Todo lo del plan Pro', 'Varios entrenadores por grupo', 'Historial completo', 'Revisión de altas el mismo día'],
          cta: 'Hablar con ventas',
        },
      ],
      headers: ['', 'Inicio', 'Pro', 'Gimnasio'],
      comparison: [
        { label: 'Alumnos activos', values: ['40', '120', 'Sin límite práctico'] },
        { label: 'Entrenadores', values: ['2', '5', 'Sin límite práctico'] },
        { label: 'Programaciones', values: ['Ilimitadas', 'Ilimitadas', 'Ilimitadas'] },
        { label: 'Exportar cuotas', values: ['No', 'CSV', 'CSV'] },
        { label: 'Avisos de inactividad', values: ['No', 'Sí', 'Sí'] },
      ],
      payment: {
        title: 'Cómo se paga',
        body: 'Transferencia bancaria o QR del Banco Económico. También se aceptan USDT y USDC por AirTM o Wallbit, con el comprobante de la operación. No se cobra en efectivo. La factura se emite a nombre del gimnasio con su NIT.',
      },
      note: 'Precios de lanzamiento en bolivianos, con dos meses gratis en el pago anual. Se revisan con los primeros gimnasios antes de fijarlos por escrito.',
    },
    faq: {
      kicker: 'Preguntas frecuentes',
      title: 'Lo que suelen preguntar antes de probar',
      items: [
        { q: '¿Tengo que dejar de usar mi método de programación?', a: 'No. Si hoy produces un PDF, sigues produciendo el mismo PDF. La app solo lo distribuye y lo conserva.' },
        { q: '¿Qué pasa si el gimnasio cierra o cambio de gimnasio?', a: 'Los ciclos ya descargados quedan en el teléfono. El acceso a las programaciones nuevas depende del gimnasio, porque son suyas.' },
        { q: '¿Se puede usar sin internet?', a: 'Sí. La programación se descarga cuando hay red y se abre sin conexión. Las cuotas y los avisos requieren conexión porque se guardan en el servidor.' },
        { q: '¿Dónde se alojan los datos de los alumnos?', a: 'En servidores con base de datos aislada por gimnasio. Solo se guardan nombre, contacto, estado de cuota y programaciones. No se piden datos de salud ni documentos de identidad.' },
        { q: '¿Hay versión para iPhone?', a: 'La app está publicada como APK firmada para Android. iOS requiere una cuenta de desarrollador de Apple y todavía no está en el plan.' },
        { q: '¿Puedo probarlo antes de pagar?', a: 'Sí. Los primeros gimnasios usan el sistema durante un mes sin costo, con acompañamiento para cargar sus programaciones.' },
      ],
    },
    download: {
      kicker: 'Descargar',
      title: 'La app se instala desde un archivo, no desde una tienda',
      lead: 'El APK está firmado por Bar Path. Al instalarlo, Android pedirá permiso para instalar aplicaciones de esta fuente; es el comportamiento normal fuera de Google Play.',
      steps: [
        { title: 'Descarga el APK', body: 'El archivo ocupa menos de 30 MB. Se instala en Android 8 o superior.' },
        { title: 'Permite la instalación', body: 'Android muestra un aviso la primera vez. Autoriza la instalación desde el navegador que usaste.' },
        { title: 'Canjea el código', body: 'Tu gimnasio te entrega un código de ocho caracteres. Se ingresa una sola vez y la programación aparece.' },
      ],
      requirements: ['Android 8.0 o superior', 'Conexión a internet para la primera descarga', 'Código de invitación del gimnasio'],
      apkNote: 'Versión 1.0.0. La actualización llega dentro de la app, sin pasar por la tienda.',
      button: 'Descargar APK',
    },
    legal: {
      title: 'Términos y privacidad',
      updated: 'Última actualización: diciembre de 2026',
      intro: 'Bar Path es un servicio operado por Alexander Villanueva Porcel, persona natural con domicilio en Cochabamba, Bolivia. Estas condiciones cubren el sitio, el panel de gimnasios y la aplicación móvil.',
      sections: [
        { title: 'Uso del servicio', body: ['El gimnasio contrata el acceso para su propio establecimiento y responde por las programaciones que publica y por la veracidad de los datos de sus alumnos.', 'El alumno usa la app para acceder a las programaciones del gimnasio al que pertenece. El contenido es del gimnasio, no de Bar Path.'] },
        { title: 'Pagos y facturación', body: ['La suscripción se paga por adelantado, por mes o por año. Se aceptan transferencias, QR del Banco Económico, USDT y USDC. No se acepta efectivo.', 'La factura se emite con los datos fiscales que el gimnasio registre. Si el pago es en criptomoneda, se registra el tipo de cambio del día y el identificador de la operación.'] },
        { title: 'Datos personales', body: ['Se recogen los datos mínimos para operar: nombre del alumno, contacto, estado de la cuota y programaciones asignadas. No se solicitan datos de salud ni documentos de identidad.', 'El tratamiento sigue la Ley 164 de protección de datos personales de Bolivia. El alumno puede pedir la baja y la eliminación de sus datos escribiendo al correo de soporte; el gimnasio conserva el historial contable que la ley exija.', 'Cada gimnasio accede solo a sus propios datos. El aislamiento se aplica en la base de datos, no solo en la interfaz.'] },
        { title: 'Cancelación', body: ['El gimnasio puede cancelar cuando quiera y conserva el acceso hasta el final del período pagado. Los ciclos ya descargados por los alumnos permanecen en sus teléfonos.'] },
        { title: 'Contacto', body: ['Soporte y consultas: hola@stuko.dev.'] },
      ],
    },
    footer: {
      tagline: 'Programaciones de halterofilia que llegan completas.',
      product: 'Producto',
      company: 'Gimnasio',
      legal: 'Legal',
      contact: 'hola@stuko.dev',
      rights: 'Bar Path. Cochabamba, Bolivia.',
    },
  },
  en: {
    meta: {
      title: 'Bar Path: weightlifting programming for your gym',
      description: 'Publish your gym programming as a PDF or link. Athletes get it in the app, online or off, while you manage athletes, fees and alerts from one panel.',
    },
    nav: { gyms: 'For gyms', athletes: 'For athletes', pricing: 'Pricing', download: 'Download', panel: 'Open the panel' },
    hero: {
      kicker: 'Weightlifting programming, in order',
      title: 'Your gym publishes the cycle. Your athletes have it that afternoon.',
      lead: 'One app for the athlete, one panel for the gym, and a PDF that stops travelling through group chats. No servers to run and no change to how you write programming.',
      primary: 'Request a walkthrough',
      secondary: 'See pricing',
      facts: [
        { value: 'PDF or link', label: 'the format you already use' },
        { value: 'Works offline', label: 'the cycle stays on the phone' },
        { value: 'Up to 40', label: 'athletes on the entry plan' },
        { value: 'Android 8+', label: 'signed APK, no store needed' },
      ],
    },
    problem: {
      kicker: 'What happens today',
      title: 'The cycle disappears between screenshots and four minute voice notes',
      lead: 'It is not a discipline problem. It is a format problem: the PDF is heavy, the link expires, and the payment sheet lives in a notebook only one person understands.',
      items: [
        { title: 'The PDF gets forwarded six times', body: 'Every week someone asks for the file again. The version the group trains from is not always the last one the coach uploaded.' },
        { title: 'Athletes do not know where they stand', body: 'Fees are tracked on paper or in a spreadsheet. When there is doubt, the answer arrives by message and depends on who replies.' },
        { title: 'The gym keeps no history', body: 'If the coach leaves, the file and the memory of who paid leave with them. The gym is left without its own record.' },
      ],
    },
    flow: {
      kicker: 'How it works',
      title: 'Three steps, none of them new for the coach',
      lead: 'The gym keeps its method. The app only makes sure the programming arrives complete and on time.',
      steps: [
        { title: 'The gym uploads the cycle', body: 'One PDF per block, with the revision number it belongs to. A link also works if the programming already lives in a spreadsheet or shared document.' },
        { title: 'The athlete links with a code', body: 'The gym generates an eight character code. The athlete redeems it once in the app and lands in the right group.' },
        { title: 'Programming shows up on its own', body: 'Open the app and the gym cycle is already downloaded. No signal in the basement is not a problem.' },
      ],
    },
    gym: {
      kicker: 'Gym panel',
      title: 'What you manage without opening a spreadsheet',
      lead: 'The panel runs in the browser, phone included. Nothing to install and no server of your own.',
      items: [
        { title: 'Programming', body: 'Upload the PDF or paste the link. Each revision is dated and assigned to the right group or athlete.' },
        { title: 'Athletes', body: 'Add, invite, set status and see the linked device. Revoke a lost phone without touching anyone else.' },
        { title: 'Monthly fees', body: 'Generate the month with a default amount, mark payments made by QR or transfer, and attach the receipt number.' },
        { title: 'Alerts', body: 'The panel flags overdue fees, athletes who have not opened the app in 30 days, and programming without a recent revision.' },
      ],
      cta: 'Request gym access',
      note: 'Billed monthly. QR and bank transfer, plus USDT and USDC for gyms that prefer dollars.',
    },
    athlete: {
      kicker: 'For athletes',
      title: 'Your cycle, your numbers and your gym on one phone',
      lead: 'The app keeps working offline. Programming downloads when there is a connection and stays on the device.',
      items: [
        { title: 'No email account', body: 'The invite code is all you need. No password signup and no email verification.' },
        { title: 'Comfortable reading', body: 'The PDF opens inside the app at your system font size. No hunting for the file in the gallery.' },
        { title: 'Cycle history', body: 'Previous blocks stay available. If you change gyms, you keep what you already downloaded.' },
      ],
      cta: 'Download the app',
    },
    pricing: {
      kicker: 'Pricing',
      title: 'You pay per gym, not per athlete',
      lead: 'Pick the plan by active athletes and coaches. Changing plans does not require migrating anything.',
      plans: [
        {
          name: 'Start', price: '249', period: 'BOB per month',
          note: 'Up to 40 athletes and 2 coaches.',
          features: ['Unlimited programming', 'Invite codes', 'Fees and receipts', 'Basic alerts', 'Email support'],
          cta: 'Start with Start',
        },
        {
          name: 'Pro', price: '449', period: 'BOB per month',
          note: 'Up to 120 athletes and 5 coaches.',
          features: ['Everything in Start', 'Group assignment', 'Inactivity alerts', 'CSV fee export', 'Priority support'],
          cta: 'Start with Pro', featured: true,
        },
        {
          name: 'Gym', price: '749', period: 'BOB per month',
          note: 'No practical limit on athletes or coaches.',
          features: ['Everything in Pro', 'Several coaches per group', 'Full history', 'Same day onboarding'],
          cta: 'Talk to us',
        },
      ],
      headers: ['', 'Start', 'Pro', 'Gym'],
      comparison: [
        { label: 'Active athletes', values: ['40', '120', 'No practical limit'] },
        { label: 'Coaches', values: ['2', '5', 'No practical limit'] },
        { label: 'Programming', values: ['Unlimited', 'Unlimited', 'Unlimited'] },
        { label: 'Fee export', values: ['No', 'CSV', 'CSV'] },
        { label: 'Inactivity alerts', values: ['No', 'Yes', 'Yes'] },
      ],
      payment: {
        title: 'How payment works',
        body: 'Bank transfer or Banco Economico QR. USDT and USDC are accepted through AirTM or Wallbit, with the transaction receipt. No cash. The invoice is issued to the gym with its tax ID.',
      },
      note: 'Launch pricing in bolivianos, two months free on annual payment. Prices are reviewed with the first gyms before they are fixed in writing.',
    },
    faq: {
      kicker: 'Common questions',
      title: 'What gyms ask before trying it',
      items: [
        { q: 'Do I have to stop using my programming method?', a: 'No. If you produce a PDF today, you keep producing the same PDF. The app only distributes it and keeps it.' },
        { q: 'What if the gym closes or I change gyms?', a: 'Cycles already downloaded stay on the phone. Access to new programming depends on the gym, because the programming belongs to them.' },
        { q: 'Does it work without internet?', a: 'Yes. Programming downloads when there is a connection and opens offline. Fees and alerts need a connection because they live on the server.' },
        { q: 'Where is athlete data stored?', a: 'On servers with a database isolated per gym. Only name, contact, fee status and programming are stored. No health data and no identity documents.' },
        { q: 'Is there an iPhone version?', a: 'The app ships as a signed Android APK. iOS needs an Apple developer account and is not in the plan yet.' },
        { q: 'Can I try it before paying?', a: 'Yes. The first gyms use the system free for a month, with help loading their programming.' },
      ],
    },
    download: {
      kicker: 'Download',
      title: 'The app installs from a file, not from a store',
      lead: 'The APK is signed by Bar Path. Android will ask for permission to install apps from this source; that is normal outside Google Play.',
      steps: [
        { title: 'Download the APK', body: 'The file is under 30 MB. It installs on Android 8 or later.' },
        { title: 'Allow the install', body: 'Android shows a warning the first time. Allow the install from the browser you used.' },
        { title: 'Redeem the code', body: 'Your gym gives you an eight character code. Enter it once and the programming appears.' },
      ],
      requirements: ['Android 8.0 or later', 'Internet for the first download', 'Invite code from your gym'],
      apkNote: 'Version 1.0.0. Updates arrive inside the app, without the store.',
      button: 'Download APK',
    },
    legal: {
      title: 'Terms and privacy',
      updated: 'Last updated: December 2026',
      intro: 'Bar Path is operated by Alexander Villanueva Porcel, a sole proprietor based in Cochabamba, Bolivia. These terms cover the website, the gym panel and the mobile app.',
      sections: [
        { title: 'Use of the service', body: ['The gym contracts access for its own facility and is responsible for the programming it publishes and for the accuracy of its athlete data.', 'Athletes use the app to reach the programming of the gym they belong to. The content belongs to the gym, not to Bar Path.'] },
        { title: 'Payment and invoicing', body: ['Subscriptions are paid in advance, monthly or yearly. Transfers, Banco Economico QR, USDT and USDC are accepted. Cash is not.', 'Invoices are issued with the tax details the gym registers. Crypto payments record the exchange rate of the day and the transaction identifier.'] },
        { title: 'Personal data', body: ['Only the minimum data to operate is collected: athlete name, contact, fee status and assigned programming. No health data and no identity documents.', 'Processing follows Bolivian Law 164 on personal data protection. Athletes can request removal by writing to support; the gym keeps whatever accounting history the law requires.', 'Each gym reaches only its own data. Isolation is enforced in the database, not just in the interface.'] },
        { title: 'Cancellation', body: ['A gym can cancel at any time and keeps access until the end of the paid period. Cycles already downloaded stay on athlete phones.'] },
        { title: 'Contact', body: ['Support and questions: hola@stuko.dev.'] },
      ],
    },
    footer: {
      tagline: 'Weightlifting programming that arrives complete.',
      product: 'Product',
      company: 'Gym',
      legal: 'Legal',
      contact: 'hola@stuko.dev',
      rights: 'Bar Path. Cochabamba, Bolivia.',
    },
  },
};
