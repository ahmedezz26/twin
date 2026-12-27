import Account from '@/components/account';
import Twin from '@/components/twin';

export default function Home() {
  return (
    <main className="relative min-h-screen bg-gradient-to-br from-slate-50 to-gray-100">
      <div className="container mx-auto px-4 py-8">
        <Account />
        <div className="max-w-4xl signed-in:max-w-6xl mx-auto">
          <h1 className="text-4xl font-bold text-center text-gray-800 mb-2">
            Welcome to my digital twin
          </h1>
          <p className="text-center text-gray-600 mb-8">
            Feel free to ask about my professional career
          </p>

          <div className="h-[600px]">
            <Twin />
          </div>

          {/* Must stay true: the 30 days are CHAT_LIFETIME in backend/database.py */}
          <p className="mt-3 text-center text-xs text-gray-600">
            Chats are saved and deleted about 30 days after the last message. Questions I can&apos;t answer are sent to
            the real Ezz.
          </p>
        </div>
      </div>
    </main>
  );
}
