import { View, Text } from 'react-native';
import { MaterialCommunityIcons } from '@expo/vector-icons';

export function BrandLogo({
  size = 'md',
  subtitle = 'Patient Health Portal',
}: {
  size?: 'sm' | 'md' | 'lg';
  subtitle?: string | null;
}) {
  const boxSize = size === 'lg' ? 'w-14 h-14 rounded-2xl' : size === 'sm' ? 'w-9 h-9 rounded-xl' : 'w-11 h-11 rounded-xl';
  const iconSize = size === 'lg' ? 30 : size === 'sm' ? 20 : 24;
  const titleSize = size === 'lg' ? 'text-2xl' : size === 'sm' ? 'text-base' : 'text-xl';

  return (
    <View className="flex-row items-center">
      <View className={`${boxSize} bg-primary items-center justify-center mr-3 shadow-sm`}>
        <MaterialCommunityIcons name="heart-pulse" size={iconSize} color="#FFFFFF" />
      </View>
      <View>
        <View className="flex-row items-center">
          <Text className={`${titleSize} font-bold text-textPrimary`} style={{ fontFamily: 'Inter_700Bold' }}>
            CarePilot
          </Text>
          <Text className={`${titleSize} font-bold text-secondary ml-1`} style={{ fontFamily: 'Inter_700Bold' }}>
            AI
          </Text>
        </View>
        {subtitle && (
          <Text className="text-[11px] text-textSecondary uppercase tracking-wider" style={{ fontFamily: 'Inter_500Medium' }}>
            {subtitle}
          </Text>
        )}
      </View>
    </View>
  );
}
