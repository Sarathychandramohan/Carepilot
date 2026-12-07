import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import * as z from 'zod';
import { useAuthStore } from '../services/authStore';
import { useNavigate } from 'react-router-dom';
import { Eye, EyeOff, ShieldCheck } from 'lucide-react';
import { BrandLogo } from '../components/BrandLogo';
import toast from 'react-hot-toast';

const loginSchema = z.object({
  identifier: z.string().min(3, 'Enter your username or email').max(255),
  password: z.string().min(6, 'Password is required'),
});

type LoginForm = z.infer<typeof loginSchema>;

export function LoginPage() {
  const login = useAuthStore(state => state.login);
  const navigate = useNavigate();
  const [showPassword, setShowPassword] = useState(false);

  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm<LoginForm>({
    resolver: zodResolver(loginSchema),
    defaultValues: { identifier: '', password: '' }
  });

  const onSubmit = async (data: LoginForm) => {
    try {
      await login(data.identifier, data.password);
      navigate('/dashboard');
      toast.success('Signed in to CarePilot Clinical Workspace');
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Sign-in failed');
    }
  };

  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-50 via-blue-50/40 to-teal-50/40 flex flex-col justify-center py-12 px-4 sm:px-6 lg:px-8">
      <div className="sm:mx-auto sm:w-full sm:max-w-md flex flex-col items-center">
        <BrandLogo size="lg" subtitle="Human-in-the-Loop Clinical Portal" />
        <p className="mt-3 text-center text-sm text-text-muted">
          Clinician Sign-In · Synthea EHR &amp; Curated RAG Workspace
        </p>
      </div>

      <div className="mt-8 sm:mx-auto sm:w-full sm:max-w-md">
        <div className="bg-white py-8 px-6 shadow-lg border border-border-subtle/80 rounded-2xl sm:px-10">
          <form className="space-y-5" onSubmit={handleSubmit(onSubmit)}>
            <div>
              <label className="block text-sm font-semibold text-text-navy">Username or email</label>
              <div className="mt-1.5">
                <input
                  {...register('identifier')}
                  type="text"
                  placeholder="dr_chen or doctor.demo@carepilot.local"
                  className="appearance-none block w-full px-3.5 py-2.5 border border-border-subtle rounded-lg shadow-sm placeholder-text-muted/70 focus:outline-none focus:ring-2 focus:ring-primary/20 focus:border-primary sm:text-sm text-text-navy"
                />
                {errors.identifier && <p className="mt-1 text-xs text-urgent font-medium">{errors.identifier.message}</p>}
              </div>
            </div>

            <div>
              <label className="block text-sm font-semibold text-text-navy">Password</label>
              <div className="mt-1.5 relative">
                <input
                  {...register('password')}
                  type={showPassword ? 'text' : 'password'}
                  placeholder="Enter clinician password"
                  className="appearance-none block w-full px-3.5 py-2.5 pr-10 border border-border-subtle rounded-lg shadow-sm placeholder-text-muted/70 focus:outline-none focus:ring-2 focus:ring-primary/20 focus:border-primary sm:text-sm text-text-navy"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword(v => !v)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-text-muted hover:text-text-navy"
                  aria-label="Toggle password visibility"
                >
                  {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                </button>
                {errors.password && <p className="mt-1 text-xs text-urgent font-medium">{errors.password.message}</p>}
              </div>
            </div>

            <button
              type="submit"
              disabled={isSubmitting}
              className="w-full flex justify-center py-2.5 px-4 border border-transparent rounded-lg shadow-sm text-sm font-bold text-white bg-gradient-to-r from-primary to-secondary hover:opacity-95 focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-primary disabled:opacity-50"
            >
              {isSubmitting ? 'Authenticating…' : 'Sign in to Workspace'}
            </button>
          </form>

          <div className="mt-6 pt-4 border-t border-border-subtle flex items-start space-x-2 text-xs text-text-muted">
            <ShieldCheck className="w-4 h-4 text-secondary shrink-0 mt-0.5" />
            <span>
              Research prototype using synthetic EHR records (Synthea). Clinician approval is strictly enforced before patient delivery.
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}
